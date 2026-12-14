"""Historical 2019-2026 market trajectories and job-role, tech-stack, and degree-payoff analytics service."""

import math

import numpy as np
import pandas as pd

from config import SURVEY_YEARS
from domain.errors import ValidationError
from domain.models import EDUCATION_LEVEL_LABELS, ProfileQuery, RoleBreakdownRow
from services.ranking_service import (
    _EDUCATION_ORDER,
    _explode_semicolon_pairs,
    _safe_float,
    _validate_iso_code,
    compute_grouped_salary_stats,
    compute_provenance,
    compute_role_breakdown,
)
from storage.parquet_store import ParquetAnalyticsStore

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
    return _validate_iso_code(cleaned)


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


def _build_trend_series_for_frame(
    df: pd.DataFrame,
    lang_base_df: pd.DataFrame,
    years: list[int],
    min_n: int,
    *,
    country_iso: str,
    country_name: str,
) -> dict[str, object]:
    """Aggregate one country or global annual trajectory preserving None gaps below min_n."""
    if not df.empty:
        usd_agg = (
            df.loc[df["salary_usd_annual"].notna()]
            .groupby("survey_year", sort=False)["salary_usd_annual"]
            .agg(["count", "median"])
        )
        ppp_agg = (
            df.loc[df["salary_ppp_usd"].notna()]
            .groupby("survey_year", sort=False)["salary_ppp_usd"]
            .agg(["count", "median"])
        )
        wm = df.loc[df["work_mode"].notna(), ["survey_year", "work_mode"]].copy()
        if not wm.empty:
            wm["is_flex"] = wm["work_mode"].isin(["remote", "hybrid"])
            rem_agg = wm.groupby("survey_year", sort=False)["is_flex"].agg(["count", "sum"])
        else:
            rem_agg = pd.DataFrame(columns=["count", "sum"])
    else:
        usd_agg = pd.DataFrame(columns=["count", "median"])
        ppp_agg = pd.DataFrame(columns=["count", "median"])
        rem_agg = pd.DataFrame(columns=["count", "sum"])

    if not lang_base_df.empty:
        lang_agg = lang_base_df.groupby("survey_year", sort=False)["_lang_match"].agg(["count", "sum"])
    else:
        lang_agg = pd.DataFrame(columns=["count", "sum"])

    median_ppp_usd: list[float | None] = []
    median_usd: list[float | None] = []
    remote_flexible_pct: list[float | None] = []
    stack_adoption_pct: list[float | None] = []
    n_measured: list[int] = []

    for yr in years:
        if yr in usd_agg.index:
            u_cnt = int(usd_agg.loc[yr, "count"])
            u_med = _safe_float(usd_agg.loc[yr, "median"]) if u_cnt >= min_n else None
        else:
            u_cnt = 0
            u_med = None
        n_measured.append(u_cnt)
        median_usd.append(u_med)

        if yr in ppp_agg.index and int(ppp_agg.loc[yr, "count"]) >= min_n:
            median_ppp_usd.append(_safe_float(ppp_agg.loc[yr, "median"]))
        else:
            median_ppp_usd.append(None)

        if yr in rem_agg.index and int(rem_agg.loc[yr, "count"]) >= min_n:
            r_cnt = int(rem_agg.loc[yr, "count"])
            r_flex = int(rem_agg.loc[yr, "sum"])
            remote_flexible_pct.append(round((100.0 * r_flex) / r_cnt, 2))
        else:
            remote_flexible_pct.append(None)

        if yr in lang_agg.index and int(lang_agg.loc[yr, "count"]) >= min_n:
            l_cnt = int(lang_agg.loc[yr, "count"])
            l_hit = int(lang_agg.loc[yr, "sum"])
            stack_adoption_pct.append(round((100.0 * l_hit) / l_cnt, 2))
        else:
            stack_adoption_pct.append(None)

    return {
        "country_iso": country_iso,
        "country_name": country_name,
        "median_ppp_usd": median_ppp_usd,
        "median_usd": median_usd,
        "remote_flexible_pct": remote_flexible_pct,
        "stack_adoption_pct": stack_adoption_pct,
        "n_measured": n_measured,
    }


class AnalyticsService:
    """Executes global and country-scoped career analytics over the cleaned survey corpus."""

    def __init__(self, store: ParquetAnalyticsStore) -> None:
        """Bind service to the Parquet analytics store."""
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
                code = _validate_iso_code(raw)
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

        if query.languages:
            lang_raw = self.store.query_columns(
                query,
                ("survey_year", "country_iso", "languages_clean"),
                include_years=False,
                include_languages=False,
            )
        else:
            lang_raw = df[["survey_year", "country_iso", "languages_clean"]] if not df.empty else pd.DataFrame(
                columns=["survey_year", "country_iso", "languages_clean"]
            )

        if not lang_raw.empty:
            has_lang = lang_raw["languages_clean"].notna() & (
                lang_raw["languages_clean"].astype("string").str.strip() != ""
            )
            lang_base = lang_raw.loc[has_lang, ["survey_year", "country_iso", "languages_clean"]].copy()
            lang_base["_lang_match"] = _match_language_mask(
                lang_base["languages_clean"],
                target_langs,
                query.language_match,
            )
        else:
            lang_base = pd.DataFrame(columns=["survey_year", "country_iso", "_lang_match"])

        name_lookup: dict[str, str] = {}
        if not df.empty:
            names = (
                df.loc[df["country_iso"].notna() & df["country_name"].notna()]
                .groupby("country_iso", sort=False)["country_name"]
                .last()
            )
            name_lookup = {str(iso): str(name) for iso, name in names.items()}

        series_list: list[dict[str, object]] = []
        for iso in normalized:
            sub = df.loc[df["country_iso"] == iso] if not df.empty else df
            l_sub = lang_base.loc[lang_base["country_iso"] == iso] if not lang_base.empty else lang_base
            series_list.append(
                _build_trend_series_for_frame(
                    sub,
                    l_sub,
                    years,
                    query.min_n,
                    country_iso=iso,
                    country_name=name_lookup.get(iso, iso),
                )
            )

        global_series = _build_trend_series_for_frame(
            df,
            lang_base,
            years,
            query.min_n,
            country_iso="GLOBAL",
            country_name="Global",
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
        return compute_role_breakdown(df, entry_pool_df=entry_pool_df)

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

        pairs = _explode_semicolon_pairs(df["languages_clean"], "language")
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

        totals = lang_frame.groupby("language", sort=False).size()
        usd_agg = (
            lang_frame.loc[lang_frame["salary_usd_annual"].notna()]
            .groupby("language", sort=False)["salary_usd_annual"]
            .agg(["count", "median"])
        )
        ppp_med = (
            lang_frame.loc[lang_frame["salary_ppp_usd"].notna()]
            .groupby("language", sort=False)["salary_ppp_usd"]
            .median()
        )

        entry_only = entry_source.loc[entry_source["exp_band"] == "0-2"]
        if not entry_only.empty:
            entry_pairs = _explode_semicolon_pairs(entry_only["languages_clean"], "language")
            entry_counts = entry_pairs["language"].value_counts()
        else:
            entry_counts = totals

        summary = pd.DataFrame({"n": totals})
        summary["n_measured"] = usd_agg["count"].reindex(summary.index).fillna(0).astype("int64")
        summary["median_usd"] = usd_agg["median"].reindex(summary.index)
        summary["median_ppp_usd"] = ppp_med.reindex(summary.index)
        summary["entry_level_n"] = entry_counts.reindex(summary.index).fillna(0).astype("int64")

        # Fall back to total n when a tiny slice has no 0-2 respondents for a language.
        has_any_entry = bool((summary["entry_level_n"] > 0).any())
        if not has_any_entry:
            summary["entry_level_n"] = summary["n"]

        valid = summary.loc[
            (summary["entry_level_n"] > 0)
            & (summary["median_ppp_usd"].notna() | summary["median_usd"].notna())
        ]
        if valid.empty:
            return []

        min_floor = min(10, query.min_n)
        filtered = valid.loc[valid["n_measured"] >= min_floor]
        if len(filtered) >= 5:
            valid = filtered

        valid = valid.sort_values(by=["n", "n_measured"], ascending=[False, False]).head(int(top_k))

        return [
            {
                "language": str(lang),
                "entry_level_n": int(row["entry_level_n"]),
                "median_ppp_usd": _safe_float(row["median_ppp_usd"]),
                "median_usd": _safe_float(row["median_usd"]),
                "n": int(row["n"]),
            }
            for lang, row in zip(valid.index.tolist(), valid.to_dict(orient="records"))
        ]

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
        if df.empty:
            return {
                "x_labels": [],
                "y_edges": [],
                "cells": [],
                "percentiles": {"p25": [], "p50": [], "p75": []},
            }

        sal_col = "salary_ppp_usd" if bool(df["salary_ppp_usd"].notna().any()) else "salary_usd_annual"
        valid = df.loc[df["years_pro"].notna() & df[sal_col].notna(), ["years_pro", sal_col]].copy()
        if valid.empty:
            return {
                "x_labels": [],
                "y_edges": [],
                "cells": [],
                "percentiles": {"p25": [], "p50": [], "p75": []},
            }

        valid["x_idx"] = pd.cut(
            valid["years_pro"].to_numpy(dtype=np.float64),
            bins=_DENSITY_X_BINS,
            labels=False,
            include_lowest=True,
        )
        valid = valid.loc[valid["x_idx"].notna()].copy()
        if valid.empty:
            return {
                "x_labels": [],
                "y_edges": [],
                "cells": [],
                "percentiles": {"p25": [], "p50": [], "p75": []},
            }
        valid["x_idx"] = valid["x_idx"].astype("int64")

        # Compute per-bucket p25 / p50 / p75 curves vectorially.
        pct_table = (
            valid.groupby("x_idx", sort=True)[sal_col]
            .quantile([0.25, 0.50, 0.75])
            .unstack()
            .reindex(range(len(_DENSITY_X_LABELS)))
        )

        p25_list = [_safe_float(pct_table.loc[i, 0.25]) if 0.25 in pct_table else None for i in range(len(_DENSITY_X_LABELS))]
        p50_list = [_safe_float(pct_table.loc[i, 0.50]) if 0.50 in pct_table else None for i in range(len(_DENSITY_X_LABELS))]
        p75_list = [_safe_float(pct_table.loc[i, 0.75]) if 0.75 in pct_table else None for i in range(len(_DENSITY_X_LABELS))]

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
            role_pairs = _explode_semicolon_pairs(with_ppp["roles_clean"], "role")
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
                            "median_ppp_usd": _safe_float(rec["median"]),
                            "n": int(rec["count"]),
                        }
                        for rec in grp.to_dict(orient="records")
                    ]

        degrees: list[dict[str, object]] = []
        for ed in _EDUCATION_ORDER:
            if ed not in stats_by_ed:
                continue
            degrees.append(
                {
                    "ed_level": ed,
                    "label": EDUCATION_LEVEL_LABELS[ed],
                    "salary": stats_by_ed[ed],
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
