"""Polymorphic CleaningStep implementations for auditable multi-year survey normalization."""

from domain.contracts import CleaningStep, PipelineContext

YEAR_COLUMN_MAP: dict[int, dict[str, str]] = {}


class SchemaUnifier(CleaningStep):
    """Maps edition-specific 2019–2026 column names into a unified canonical schema."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Unify year-specific column drift while preserving raw source fields."""
        pass


class ReplayDeduplicator(CleaningStep):
    """Removes exact full-row replays and quarantines conflicting duplicate primary keys."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Filter exact row replays and quarantine records sharing `(survey_year, response_id)` with differing values."""
        pass


class IdentityValidator(CleaningStep):
    """Quarantines records lacking a valid respondent identifier or geographic country."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Move rows with missing ID, missing country, or non-geographic pseudo-country into quarantine."""
        pass


class ProfileNormalizer(CleaningStep):
    """Normalizes professional experience, education degree tiers, work modes, roles, and tech stacks."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Derive clean `years_pro`, `exp_band`, `ed_level`, `work_mode`, `roles_clean`, and `languages_clean` columns."""
        pass


class CompensationNormalizer(CleaningStep):
    """Normalizes raw multi-currency and multi-frequency compensation into annual USD without zero-filling."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Convert local pay via regex ISO-4217 currency, frequency multipliers, and annual FX; flag out-of-bounds as NaN + review."""
        pass


class CountryMacroJoiner(CleaningStep):
    """Validates and left-joins country ISO codes against World Bank PPP and World Happiness with lag tracking."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        pass

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Perform validated `many_to_one` macro join (`<= 3 yr` carry-forward), compute `salary_ppp_usd`, and log unmatched countries."""
        pass
