# Contribution — Mohamad W. M. Alhaddad

- **Student ID:** 2509115109
- **GitHub:** [iLoTeKk](https://github.com/iLoTeKk)
- **Role:** Team lead, architecture and integration

## Project setup and coordination
- Created the repository, the layered structure (`domain/`, `pipeline/`, `storage/`, `services/`, `web/`, `tests/`) and the initial module skeletons.
- Reviewed and merged the team's pull requests (#1–#8) and integrated each member's work.

## Domain layer (`domain/`)
- `ProfileQuery` and `RankingWeights` validation (filters, years, weights, input limits).
- The error hierarchy that maps to clean HTTP and CLI errors, and the result models used by the services.

## Data pipeline (`pipeline/`)
- The cleaning steps in `steps.py`: schema unification across 2019–2026, replay and conflicting-ID handling, identity checks, profile normalization, compensation normalization and the World Bank / World Happiness join.
- World Bank PPP and exchange-rate parsing, the euro-rebasing fix and the country name map (`reference.py`).
- `runner.py`, which enforces row conservation (kept + replays + quarantined = raw) and unique keys.
- Later data-quality fixes: stale official exchange rates, yearly pay entered as monthly (and the reverse), experience longer than the respondent's age allows, and expired exchange-rate series.

## Storage (`storage/`)
- Parquet writing and Polars lazy reading that loads only the needed rows and columns (`parquet_store.py`).
- DuckDB persistence with transactions, parameterized SQL and the Parquet parity check (`duckdb_repo.py`).

## Services (`services/`)
- Country ranking, country profile, comparison, trends and analytics calculations, plus the shared statistics in `aggregations.py`.

## Web app (`web/`)
- The FastAPI app factory, error handlers, security headers and the Data Trust page (`audit.html`).
- Features: New Grad default, likely salary ranges, "why this country" explanations, cautious ranking and the stay-or-go comparison.

## Quality and documentation
- `README.md`, `CLEANING_REPORT.md` and `requirements.txt`.
- Tests, bug fixes, edge-case handling and security hardening across the CLI, API and pipeline.
