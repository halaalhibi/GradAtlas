"""Typed domain models, query validators, and analytical DTOs for GradAtlas."""

from dataclasses import dataclass, field
from typing import Literal

from config import DEFAULT_MIN_SAMPLE_SIZE, SURVEY_YEARS

PayMode = Literal["ppp", "nominal"]
MatchMode = Literal["any", "all"]
ExclusionBucket = Literal["insufficient_sample", "incomplete_macro"]

EXPERIENCE_BAND_LABELS: dict[str, str] = {
    "0-2": "New Grad (0–2 yrs)",
    "3-5": "Junior (3–5 yrs)",
    "6-10": "Mid-Level (6–10 yrs)",
    "10+": "Senior+ (10+ yrs)",
}

WORK_MODE_LABELS: dict[str, str] = {
    "remote": "Fully Remote",
    "hybrid": "Hybrid",
    "in_person": "In-Person",
}

EDUCATION_LEVEL_LABELS: dict[str, str] = {
    "bachelors": "Bachelor's Degree",
    "masters": "Master's Degree",
    "doctoral": "Doctoral / PhD",
    "non_degree": "Self-Taught / Non-Degree",
    "professional": "Associate / Professional",
}

CANONICAL_JOB_ROLES: tuple[str, ...] = (
    "Full-Stack Developer",
    "Backend Developer",
    "Frontend Developer",
    "Mobile Developer",
    "AI / ML & Data Scientist",
    "Data Engineer",
    "Data / Business Analyst",
    "DevOps / Cloud / SRE",
    "Desktop / Enterprise Developer",
    "Embedded / Systems Developer",
    "QA / Test Engineer",
    "Security Professional",
    "Game / Graphics Developer",
    "Engineering Manager / Architect",
)


@dataclass(slots=True)
class ProfileQuery:
    """Validated career profile filter applied across Ranker, Compare, Trends, and Analytics."""

    roles: tuple[str, ...] = ()
    role_match: MatchMode = "any"
    languages: tuple[str, ...] = ()
    language_match: MatchMode = "any"
    ed_level: str | None = None
    exp_band: str | None = None
    work_mode: str | None = None
    year_start: int = 2024
    year_end: int = max(SURVEY_YEARS)
    min_n: int = DEFAULT_MIN_SAMPLE_SIZE

    def __post_init__(self) -> None:
        """Normalize tuple inputs and validate enum values, year bounds, and min_n threshold."""
        pass


@dataclass(slots=True)
class RankingWeights:
    """User-configurable priority weights for the 0–100 Country Match Score."""

    pay_weight: float = 45.0
    qol_weight: float = 25.0
    demand_weight: float = 15.0
    remote_weight: float = 15.0
    pay_mode: PayMode = "ppp"

    def __post_init__(self) -> None:
        """Validate weight ranges (0..100), non-zero sum, and pay_mode literal."""
        pass

    @property
    def total_weight(self) -> float:
        """Return sum of raw user priority weights."""
        pass

    @property
    def normalized(self) -> dict[str, float]:
        """Return priority weights scaled to sum to 1.0."""
        pass


@dataclass(frozen=True, slots=True)
class YearAuditMetrics:
    """Row-level conservation accounting for a single survey edition."""

    survey_year: int
    raw_rows: int
    replays_removed: int
    quarantined_rows: int
    kept_rows: int
    review_flagged_rows: int
    measured_salaries: int
    recovered_fx_salaries: int

    @property
    def reconciled(self) -> bool:
        """Verify physical row conservation (kept + replays + quarantined == raw_rows)."""
        pass


@dataclass(frozen=True, slots=True)
class AuditRunSummary:
    """Aggregate audit record persisted in DuckDB for every ETL execution."""

    run_id: str
    ran_at: str
    survey_years: list[int]
    raw_rows: int
    replays_removed: int
    quarantined_rows: int
    kept_rows: int
    review_flagged_rows: int
    measured_salaries: int
    recovered_fx_salaries: int
    salary_coverage_pct: float
    unmatched_countries: list[str]
    review_reasons: dict[str, int]
    quarantine_reasons: dict[str, int]
    per_year: list[YearAuditMetrics] = field(default_factory=list)
    latest_ppp_year: int | None = None
    latest_happiness_year: int | None = None


@dataclass(frozen=True, slots=True)
class QuarantineRecord:
    """Rejected raw row with exact quarantine reason and serialized source attributes."""

    run_id: str
    survey_year: int
    response_id: str | None
    reason: str
    raw_payload_json: str


@dataclass(frozen=True, slots=True)
class ProvenanceSummary:
    """Transparent disclosure of underlying survey and macroeconomic vintage years."""

    survey_year_min: int
    survey_year_max: int
    ppp_year_min: int | None
    ppp_year_max: int | None
    happiness_year_min: int | None
    happiness_year_max: int | None
    total_filtered_responses: int
    total_measured_salaries: int


@dataclass(frozen=True, slots=True)
class SalaryStats:
    """Honest compensation summary reporting Median, IQR (p25-p75), Pooled Mean, n, and Coverage."""

    n_total: int
    n_measured: int
    coverage_pct: float
    median_usd: float | None
    p25_usd: float | None
    p75_usd: float | None
    iqr_usd: float | None
    pooled_mean_usd: float | None
    median_ppp_usd: float | None
    p25_ppp_usd: float | None
    p75_ppp_usd: float | None
    iqr_ppp_usd: float | None
    pooled_mean_ppp_usd: float | None


@dataclass(frozen=True, slots=True)
class CountryRankRow:
    """Ranked eligible country entry meeting min_n and macroeconomic completeness."""

    rank: int
    country_iso: str
    country_name: str
    composite_score: float
    score_breakdown: dict[str, float]
    salary: SalaryStats
    remote_flexible_pct: float | None
    remote_measured_n: int
    happiness_score: float
    ppp_price_ratio: float
    ppp_source_year: int
    happiness_source_year: int


@dataclass(frozen=True, slots=True)
class SuppressedCountryRow:
    """Transparently excluded country failing min_n threshold or missing macro coverage."""

    country_iso: str
    country_name: str
    exclusion_bucket: ExclusionBucket
    reason: str
    n_total: int
    n_measured: int
    median_usd: float | None


@dataclass(frozen=True, slots=True)
class RoleBreakdownRow:
    """Career and compensation metrics for a canonical developer job role."""

    role: str
    n_total: int
    n_measured: int
    entry_level_share_pct: float | None
    salary: SalaryStats
    remote_flexible_pct: float | None
    top_languages: list[str]


@dataclass(frozen=True, slots=True)
class SensitivityBound:
    """Worst-case and best-case all-respondent rate bounds accounting for missing answers."""

    metric_name: str
    measured_rate_pct: float
    lower_bound_all_pct: float
    upper_bound_all_pct: float
    missing_count: int
    total_count: int


@dataclass(frozen=True, slots=True)
class CountryDossier:
    """Deep single-country career profile across experience stages, roles, stacks, and degrees."""

    country_iso: str
    country_name: str
    ppp_price_ratio: float | None
    ppp_source_year: int | None
    happiness_score: float | None
    happiness_source_year: int | None
    overall_salary: SalaryStats
    remote_breakdown: dict[str, float]
    by_experience_band: list[dict[str, object]]
    top_roles: list[RoleBreakdownRow]
    top_languages: list[dict[str, object]]
    by_education: list[dict[str, object]]
