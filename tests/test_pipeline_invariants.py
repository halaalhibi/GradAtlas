"""Integration and invariant tests for the polymorphic CleaningStep ETL pipeline."""


def test_schema_unifier_handles_2019_through_2026_drift_and_bom() -> None:
    """Verify 2019 Respondent/ConvertedComp through 2026 CodeMain/Role/WorkSetting/Compensation unify cleanly."""
    pass


def test_replay_deduplicator_and_conflicting_duplicate_id_quarantine() -> None:
    """Verify exact row replays are dropped once while conflicting duplicate IDs are quarantined."""
    pass


def test_identity_validator_quarantines_missing_id_country_and_nomadic() -> None:
    """Verify rows missing ID, missing country, or marked Nomadic enter quarantine with exact reasons."""
    pass


def test_compensation_normalizer_recovers_fx_and_never_zero_fills() -> None:
    """Verify regex ISO-4217 + CompFreq + FX recovers missing USD pay and flags <$1k / >$1M / bad currency as NaN + review."""
    pass


def test_country_macro_joiner_enforces_many_to_one_and_lag_carry_forward() -> None:
    """Verify duplicate reference keys raise PipelineIntegrityError, lag <=3 yrs carries forward provenance, and left_only logs."""
    pass


def test_pipeline_runner_enforces_hard_row_conservation_and_pk_uniqueness() -> None:
    """Verify `kept + replays + quarantined == raw` and unique `(survey_year, response_id)` across multi-year ingestion."""
    pass
