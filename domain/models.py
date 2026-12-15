"""Typed domain models, query validators, and analytical DTOs for GradAtlas."""

from dataclasses import dataclass, field
import math
from typing import Literal

from config import DEFAULT_MIN_SAMPLE_SIZE, SURVEY_YEARS
from domain.errors import ValidationError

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

_CANONICAL_ROLE_BY_CASEFOLD: dict[str, str] = {
    role.casefold(): role for role in CANONICAL_JOB_ROLES
}

_MAX_MIN_SAMPLE_SIZE: int = 10_000
_MAX_FILTER_TOKENS: int = 100
_MAX_TOKEN_LENGTH: int = 100


def _normalize_string_tuple(
    values: tuple[str, ...] | list[str],
    field_name: str,
    *,
    canonical_lookup: dict[str, str] | None = None,
) -> tuple[str, ...]:
    """Strip, drop blanks, guard against delimiter injection, snap casing, and deduplicate."""
    if isinstance(values, (str, bytes)):
        raise ValidationError(f"{field_name} must be a tuple or list of strings, not a bare string.")
    try:
        items = list(values)
    except TypeError as exc:
        raise ValidationError(f"{field_name} must be an iterable of strings.") from exc

    cleaned: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise ValidationError(f"Every entry in {field_name} must be a string.")
        if "\x00" in item or ";" in item:
            raise ValidationError(
                f"Entries in {field_name} cannot contain ';' or null characters (pass multiple parameters instead)."
            )
        token = item.strip()
        if not token:
            continue
        if len(token) > _MAX_TOKEN_LENGTH:
            raise ValidationError(
                f"Entries in {field_name} cannot exceed {_MAX_TOKEN_LENGTH} characters."
            )
        if canonical_lookup is not None:
            token = canonical_lookup.get(token.casefold(), token)
        cleaned.append(token)
    unique = tuple(dict.fromkeys(cleaned))
    if len(unique) > _MAX_FILTER_TOKENS:
        raise ValidationError(
            f"{field_name} cannot contain more than {_MAX_FILTER_TOKENS} distinct values."
        )
    return unique


def _normalize_optional_choice(
    value: str | None,
    allowed: dict[str, str],
    field_name: str,
) -> str | None:
    """Normalize blank strings to None and validate membership against allowed enum keys."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field_name} must be a string or None.")
    cleaned = value.strip()
    if not cleaned or cleaned.casefold() == "any":
        return None
    if cleaned not in allowed:
        raise ValidationError(
            f"Unsupported {field_name} {cleaned!r}. Expected one of {list(allowed)}."
        )
    return cleaned


def _require_int(value: int, field_name: str) -> int:
    """Ensure value is a true integer (rejecting booleans and floats)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field_name} must be an integer (received {value!r}).")
    return value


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
        self.roles = _normalize_string_tuple(
            self.roles,
            "roles",
            canonical_lookup=_CANONICAL_ROLE_BY_CASEFOLD,
        )
        self.languages = _normalize_string_tuple(self.languages, "languages")

        if self.role_match not in ("any", "all"):
            raise ValidationError(
                f"Invalid role_match mode {self.role_match!r}. Expected 'any' or 'all'."
            )
        if self.language_match not in ("any", "all"):
            raise ValidationError(
                f"Invalid language_match mode {self.language_match!r}. Expected 'any' or 'all'."
            )

        self.ed_level = _normalize_optional_choice(
            self.ed_level, EDUCATION_LEVEL_LABELS, "ed_level"
        )
        self.exp_band = _normalize_optional_choice(
            self.exp_band, EXPERIENCE_BAND_LABELS, "exp_band"
        )
        self.work_mode = _normalize_optional_choice(
            self.work_mode, WORK_MODE_LABELS, "work_mode"
        )

        self.year_start = _require_int(self.year_start, "year_start")
        self.year_end = _require_int(self.year_end, "year_end")
        self.min_n = _require_int(self.min_n, "min_n")

        min_yr, max_yr = min(SURVEY_YEARS), max(SURVEY_YEARS)
        if not (min_yr <= self.year_start <= max_yr) or not (min_yr <= self.year_end <= max_yr):
            raise ValidationError(
                f"Survey year bounds must fall within {min_yr}–{max_yr} "
                f"(received {self.year_start}–{self.year_end})."
            )
        if self.year_start > self.year_end:
            raise ValidationError(
                f"year_start ({self.year_start}) cannot exceed year_end ({self.year_end})."
            )
        if not (1 <= self.min_n <= _MAX_MIN_SAMPLE_SIZE):
            raise ValidationError(
                f"min_n must be between 1 and {_MAX_MIN_SAMPLE_SIZE} (received {self.min_n})."
            )


@dataclass(slots=True)
class RankingWeights:
    """User-configurable priority weights for the 0–100 Country Match Score."""

    pay_weight: float = 45.0
    qol_weight: float = 25.0
    demand_weight: float = 15.0
    remote_weight: float = 15.0
    pay_mode: PayMode = "ppp"
    cautious: bool = False

    def __post_init__(self) -> None:
        """Validate weight ranges (0..100), non-zero sum, and pay_mode literal."""
        for attr in ("pay_weight", "qol_weight", "demand_weight", "remote_weight"):
            raw = getattr(self, attr)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValidationError(f"{attr} must be a finite number (received {raw!r}).")
            val = float(raw)
            if not math.isfinite(val) or not (0.0 <= val <= 100.0):
                raise ValidationError(f"{attr} must be between 0 and 100 (received {raw!r}).")
            setattr(self, attr, val)

        if not isinstance(self.cautious, bool):
            raise ValidationError(f"cautious must be true or false (received {self.cautious!r}).")
        if self.pay_mode not in ("ppp", "nominal"):
            raise ValidationError(
                f"Invalid pay_mode {self.pay_mode!r}. Expected 'ppp' or 'nominal'."
            )
        if self.total_weight <= 0.0:
            raise ValidationError("At least one ranking priority weight must be greater than zero.")

    @property
    def total_weight(self) -> float:
        """Return sum of raw user priority weights."""
        return self.pay_weight + self.qol_weight + self.demand_weight + self.remote_weight

    @property
    def normalized(self) -> dict[str, float]:
        """Return priority weights scaled to sum to 1.0."""
        total = self.total_weight
        return {
            "pay": self.pay_weight / total,
            "qol": self.qol_weight / total,
            "demand": self.demand_weight / total,
            "remote": self.remote_weight / total,
        }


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
        return (
            self.raw_rows >= 0
            and self.kept_rows >= 0
            and self.replays_removed >= 0
            and self.quarantined_rows >= 0
            and (self.kept_rows + self.replays_removed + self.quarantined_rows == self.raw_rows)
        )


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

    @property
    def reconciled(self) -> bool:
        """Verify global row conservation (kept + replays + quarantined == raw_rows)."""
        return self.kept_rows + self.replays_removed + self.quarantined_rows == self.raw_rows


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
    n_measured_ppp: int


@dataclass(frozen=True, slots=True)
class CountryRankRow:
    """Ranked eligible country entry meeting min_n and macroeconomic completeness."""

    rank: int
    country_iso: str
    country_name: str
    composite_score: float
    score_breakdown: dict[str, float | None]
    salary: SalaryStats
    remote_flexible_pct: float | None
    remote_measured_n: int
    happiness_score: float
    ppp_price_ratio: float
    ppp_source_year: int
    happiness_source_year: int
    pay_median_range: tuple[float, float] | None
    pay_scored_usd: float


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
    share_pct: float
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
