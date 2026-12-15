"""Country ranking, composite scoring, country career dossier, and head-to-head comparison service."""

import csv
from dataclasses import asdict, replace
import io
import math

import numpy as np
import pandas as pd

from domain.contracts import AnalyticsStore
from domain.errors import NotFoundError, ValidationError
from domain.models import (
    CountryDossier,
    CountryRankRow,
    EDUCATION_LEVEL_LABELS,
    EXPERIENCE_BAND_LABELS,
    ProfileQuery,
    RankingWeights,
    SensitivityBound,
    SuppressedCountryRow,
)
from services.aggregations import (
    EDUCATION_ORDER,
    EXPERIENCE_ORDER,
    compute_grouped_salary_stats,
    compute_median_ranges,
    compute_provenance,
    compute_remote_flexible_rates,
    compute_role_breakdown,
    compute_salary_stats,
    compute_tag_shares,
    empty_salary_stats,
    safe_float,
    safe_int,
    suppress_small_samples,
    validate_iso_code,
)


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


class RankingService:
    """Computes purchasing-power rankings, single-country career dossiers, and multi-country comparisons."""

    def __init__(self, store: AnalyticsStore) -> None:
        """Bind service to a columnar analytics store."""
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

        pay_column = "salary_ppp_usd" if weights.pay_mode == "ppp" else "salary_usd_annual"
        pay_ranges = compute_median_ranges(valid, "country_iso", pay_column)
        remote_rates = compute_remote_flexible_rates(valid, "country_iso")
        remote_n_by_iso = remote_rates["n"].to_dict()
        remote_pct_by_iso = remote_rates["pct"].to_dict()

        eligible_records: list[dict[str, object]] = []
        for iso, meta in zip(latest_meta.index.tolist(), latest_meta.to_dict(orient="records")):
            iso_str = str(iso)
            sal = salary_by_iso[iso_str]
            cname = str(meta["country_name"]) if pd.notna(meta["country_name"]) else iso_str
            ppp_ratio = safe_float(meta["ppp_price_ratio"], digits=4)
            ppp_year = safe_int(meta["ppp_source_year"])
            happiness = safe_float(meta["happiness_score"], digits=3)
            hap_year = safe_int(meta["happiness_source_year"])

            n_ppp = sal.n_measured_ppp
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
            pay_range = pay_ranges.get(iso_str)
            # Cautious mode scores the low end of the median's 95% range, so thin samples cannot win by luck.
            if weights.cautious and pay_range is not None:
                pay_raw = pay_range[0]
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
                    "pay_median_range": pay_range,
                }
            )

        ranked = self._score_countries(eligible_records, weights)
        suppressed.sort(key=lambda r: (-r.n_measured, -r.n_total, r.country_name))
        return {
            "ranked": ranked,
            "suppressed": suppressed,
            "provenance": provenance,
            "global_salary": global_salary,
        }

    @staticmethod
    def _score_countries(
        eligible_records: list[dict[str, object]],
        weights: RankingWeights,
    ) -> list[CountryRankRow]:
        """Scale the four pillars to 0-100, blend them by weight, and return rows in rank order."""
        if not eligible_records:
            return []
        ranked: list[CountryRankRow] = []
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
                        # A missing remote rate is scored as the neutral median but never shown as measured.
                        "remote": safe_float(rec["s_remote"]) if pd.notna(rec["remote_raw"]) else None,
                    },
                    salary=rec["salary"],
                    remote_flexible_pct=safe_float(rec["remote_flexible_pct"]),
                    remote_measured_n=int(rec["remote_measured_n"]),
                    happiness_score=round(float(rec["happiness_score"]), 3),
                    ppp_price_ratio=round(float(rec["ppp_price_ratio"]), 4),
                    ppp_source_year=int(rec["ppp_source_year"]),
                    happiness_source_year=int(rec["happiness_source_year"]),
                    pay_median_range=rec["pay_median_range"],
                    pay_scored_usd=round(float(rec["pay_raw"]), 2),
                )
            )
        return ranked

    def home_baseline(
        self,
        home_iso: str,
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> dict[str, object]:
        """Summarize staying in the home country: local pay, happiness, and pay when working fully remote."""
        iso = validate_iso_code(home_iso)
        pay_column = "salary_ppp_usd" if weights.pay_mode == "ppp" else "salary_usd_annual"
        # Remote pay ignores the work-mode filter, which would otherwise hide every remote worker.
        df = self.store.query_columns(
            query,
            ("survey_year", "country_name", "work_mode", pay_column, "happiness_score"),
            country_isos=[iso],
            include_work_mode=False,
        )
        local = df if query.work_mode is None else df.loc[df["work_mode"] == query.work_mode]
        pay = local[pay_column].dropna()
        remote_pay = df.loc[df["work_mode"] == "remote", pay_column].dropna()
        latest = df.sort_values("survey_year", kind="mergesort")
        names = latest["country_name"].dropna()
        happiness = latest["happiness_score"].dropna()
        return {
            "country_iso": iso,
            "country_name": str(names.iloc[-1]) if not names.empty else None,
            "pay_mode": weights.pay_mode,
            "median_pay": safe_float(pay.median()) if len(pay) >= query.min_n else None,
            "n_measured": int(len(pay)),
            "remote_median_pay": (
                safe_float(remote_pay.median()) if len(remote_pay) >= query.min_n else None
            ),
            "n_remote": int(len(remote_pay)),
            "happiness_score": safe_float(happiness.iloc[-1], digits=3) if not happiness.empty else None,
        }

    def get_country_dossier(
        self,
        country_iso: str,
        query: ProfileQuery,
    ) -> CountryDossier:
        """Build a deep career dossier for one country across experience bands, job roles, stacks, and degrees."""
        iso = validate_iso_code(country_iso)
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

        ppp_price_ratio = safe_float(ppp_vals.iloc[-1], digits=4) if not ppp_vals.empty else None
        ppp_source_year = safe_int(ppp_yrs.iloc[-1]) if not ppp_yrs.empty else None
        happiness_score = safe_float(hap_vals.iloc[-1], digits=3) if not hap_vals.empty else None
        happiness_source_year = safe_int(hap_yrs.iloc[-1]) if not hap_yrs.empty else None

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
                "salary": suppress_small_samples(stats_by_band[band], query.min_n),
            }
            for band in EXPERIENCE_ORDER
            if band in stats_by_band
        ]

        # Top job roles & top languages inside this country.
        top_roles = [
            replace(row, salary=suppress_small_samples(row.salary, query.min_n))
            for row in compute_role_breakdown(df, entry_pool_df=exp_df)
        ]

        top_languages: list[dict[str, object]] = [
            {"language": language, "share_pct": pct, "n": n}
            for language, pct, n in compute_tag_shares(df["languages_clean"])
        ]

        stats_by_ed = compute_grouped_salary_stats(df, "ed_level")
        by_education: list[dict[str, object]] = [
            {
                "ed_level": ed,
                "label": EDUCATION_LEVEL_LABELS[ed],
                "salary": suppress_small_samples(stats_by_ed[ed], query.min_n),
            }
            for ed in EDUCATION_ORDER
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
            code = validate_iso_code(raw)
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
                happiness = safe_float(hap_s.iloc[-1], digits=3) if not hap_s.empty else None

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

                for shares_out, column in (
                    (role_shares, "roles_clean"),
                    (language_shares, "languages_clean"),
                ):
                    shares = [
                        {"name": name, "pct": pct} for name, pct, _ in compute_tag_shares(sub[column])
                    ]
                    shares_out.append({"country_iso": iso, "shares": shares})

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
                                "salary": suppress_small_samples(
                                    band_stats.get(band, empty_salary_stats()), query.min_n
                                ),
                            }
                            for band in EXPERIENCE_ORDER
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
                "n_measured_ppp",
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
                "pay_median_low",
                "pay_median_high",
                "pay_scored_usd",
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
                    b["pay"],
                    b["qol"],
                    b["demand"],
                    "" if b["remote"] is None else b["remote"],
                    s.n_total,
                    s.n_measured,
                    s.n_measured_ppp,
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
                    *(row.pay_median_range or ("", "")),
                    row.pay_scored_usd,
                ]
            )
        return buf.getvalue()
