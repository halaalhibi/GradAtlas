# GradAtlas

> Post-graduation global career, job-role, and purchasing-power decision platform built on auditable cleaning of **544,766** multi-year developer survey responses (`2019–2026`), World Bank WDI macroeconomic indicators, and the World Happiness Report (`2011–2025`).

## Overview

GradAtlas helps graduating software and data engineers evaluate two connected career decisions:

1. **Where to work (`/`, `/compare`, `/trends`):** Filter by target job role, tech stack (`ANY` / `ALL` matching), experience stage, degree, work mode, and year window, then rank countries on a weighted `0–100` composite score (the web app starts with new graduates, `0–2` years of experience; choose Experience = Any for everyone). Each ranked country also gets a 95% range for its median pay and a one-sentence explanation of its score, balancing **Purchasing-Power Parity (PPP) or Nominal USD pay**, **Quality of Life (World Happiness)**, **local developer market demand** (estimated from the number of matching survey respondents), and **remote flexibility**.
2. **Which job role, stack, and degree to target (`/analytics`):** Inspect the share of new graduates in each role versus compensation across 14 canonical job roles, programming language quadrants, 2D experience-by-salary density heatmaps (`p25`/`p50`/`p75`), degree payoff (`Bachelor's` vs. `Master's` vs. `Doctoral` vs. `Self-Taught`), and within-country local vs. remote salary arbitrage.
3. **Glass-box data governance (`/audit`):** Every row is conserved (`kept + replays + quarantined == raw`), outliers are flagged as `NaN` rather than zero-filled, omitted survey questions (`2020–2021` `RemoteWork`) remain honest `null` gaps with missing-data sensitivity bounds, and every quarantined raw record is searchable through DuckDB.

See [CLEANING_REPORT.md](CLEANING_REPORT.md) for the complete step-by-step data-cleaning report, per-year reconciliation table, and 19 real-world dirty-data fixes.

---

## Architecture & Tech Stack

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **ETL & Cleaning** | **Python 3.13 + Pandas + NumPy** | Vectorized 6-stage `CleaningStep` pipeline (`pipeline/`), currency/FX recovery, ISO-3 harmonization, `many_to_one` macro join validation |
| **Relational DB** | **DuckDB (`data/processed/gradatlas.duckdb`)** | ACID persistence of `clean_responses`, `audit_runs`, `quarantine_rows`, and `country_indicators` with primary-key integrity |
| **Columnar Store** | **Parquet (Zstd) + Polars (`storage/parquet_store.py`)** | `9.84 MB` Zstd-compressed `clean_responses.parquet` (`108×` smaller than `1.06 GB` raw files) with lazy row-predicate & column projection pushdown |
| **Services** | **Vectorized Pandas + NumPy (`services/`)** | Country ranking, career dossiers, 2–4 country comparison & sensitivity bounds, 2019–2026 trends, role/stack/degree/arbitrage analytics |
| **Web & API** | **FastAPI + Uvicorn + Jinja2 + Apache ECharts** | 5 HTML views, 15 typed `/api/v1/*` JSON/CSV endpoints, OpenAPI `/docs`, offline-vendored Apache ECharts + world map |

---

## Quickstart

### 1. Create Environment & Install Dependencies
```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Fetch Raw Datasets & Run Auditable Ingestion
```bash
python cli.py fetch
python cli.py ingest
```
Or download missing files and ingest in a single command:
```bash
python cli.py ingest --fetch
```

### 3. Launch the Web Application
```bash
python cli.py serve
```
Open `http://127.0.0.1:8000` (interactive Swagger API docs at `http://127.0.0.1:8000/docs`).

### 4. Operational CLI Commands
```bash
python cli.py audit
python cli.py rank --role "Backend Developer" --lang Python --exp-band 0-2 --min-n 30
python cli.py rank --pay-mode nominal --csv > rankings.csv
python cli.py rank --exp-band 0-2 --cautious --home EGY
pytest
```

---

## Web Views & REST API

| View / Endpoint | Description |
| :--- | :--- |
| `/` | Personal Country Ranker (optional *Be cautious* mode that scores pay on the low end of each median's 95% range, and an optional home country showing pay and happiness versus staying), World Map, Nominal vs. PPP Reality Check, Country Career Dossier drawer, and transparent suppression panels |
| `/compare` | 2–4 Country Head-to-Head Showdown with career pay curves (IQR ribbons), role/stack shares, and remote missing-data sensitivity bounds |
| `/trends` | 2019–2026 Historical Market Trajectory with explicit `null` coverage gaps (`2020–2021` `RemoteWork`) and year-over-year table |
| `/analytics` | Job Role Decision Matrix, Tech Stack Quadrant, Experience × Salary Density Heatmap, Degree Payoff, and Remote Arbitrage |
| `/audit` | 4-Stage Pipeline Explorer, Row Reconciliation Waterfall, Per-Year Audit Ledger, and searchable DuckDB Quarantine Inspector |
| `/api/v1/*` | `/status`, `/catalog`, `/rankings`, `/rankings/export.csv`, `/countries/{iso}`, `/compare`, `/trends`, `/analytics/{roles,languages,experience-density,education,remote-arbitrage}`, `/audit`, `/audit/quarantine`, `POST /admin/ingest` |

---

## Repository Structure

Every tracked folder and script in the repository serves a distinct layer:

```text
GradAtlas/
├── cli.py                               # Argument-parsed CLI (fetch, ingest, serve, audit, rank)
├── config.py                            # Runtime AppConfig, paths, thresholds, and dataset manifests
├── requirements.txt                     # Python package dependencies for pip install -r requirements.txt
├── pytest.ini                           # Pytest import path and test folder, so `pytest` works on a fresh clone
├── .gitignore                           # Excludes virtualenvs, caches, local notes, and downloaded/generated data
├── CLEANING_REPORT.md                   # Step-by-step data-cleaning report and per-year audit ledger
├── README.md                            # Project overview, setup instructions, and repository map
├── contributions/                     # One file per team member: <NAME>_<STUDENT_ID>_<GITHUB_USERNAME>.md
├── domain/                              # Core data models, error types, and abstract interfaces
│   ├── __init__.py                      # Package initializer
│   ├── errors.py                        # Structured GradAtlasError hierarchy (403/404/409/422/502/503/500)
│   ├── models.py                        # Validated ProfileQuery, RankingWeights, and analytical DTOs
│   └── contracts.py                     # ABCs: CleaningStep, MetadataRepository, AnalyticsStore
├── pipeline/                            # Auditable ETL ingestion & vectorized Pandas cleaning
│   ├── __init__.py                      # Package initializer
│   ├── fetcher.py                       # Concurrent atomic downloader with SHA-256 manifest logging
│   ├── loaders.py                       # Boundary CSV loader (UTF-8 BOM, string IDs, explicit NA)
│   ├── reference.py                     # World Bank PPP/FX parsers, World Happiness loader, ISO-3 map
│   ├── steps.py                         # 6 polymorphic vectorized CleaningStep implementations
│   └── runner.py                        # ETL orchestrator enforcing row conservation and PK uniqueness
├── storage/                             # Dual persistence engines (DuckDB SQL + Parquet/Polars)
│   ├── __init__.py                      # Package initializer
│   ├── duckdb_repo.py                   # Transactional DuckDB ledger + clean_responses SQL table
│   └── parquet_store.py                 # Zstd Parquet writer & Polars lazy predicate/column pushdown
├── services/                            # Vectorized Pandas/NumPy business logic & governance
│   ├── __init__.py                      # Package initializer
│   ├── aggregations.py                  # Shared salary stats, small-sample suppression, role & tag shares
│   ├── ranking_service.py               # 0-100 country ranking, Country Dossier, Compare & CSV export
│   ├── analytics_service.py             # 2019-2026 trends, role/language/density/degree/arbitrage lab
│   └── audit_service.py                 # System readiness, ingestion orchestration & quarantine search
├── web/                                 # FastAPI backend, Jinja2 templates, and ECharts frontend
│   ├── __init__.py                      # Package initializer
│   ├── app.py                           # FastAPI app factory, static mounting, global error handlers
│   ├── dependencies.py                  # ServiceContainer DI wiring & URL query-parameter parsers
│   ├── routes_api.py                    # 15 typed /api/v1/* JSON & CSV endpoints
│   ├── routes_pages.py                  # HTML view routes (/, /compare, /trends, /analytics, /audit)
│   ├── templates/                       # Server-rendered HTML shells
│   │   ├── base.html                    # Shared layout, nav, career profile bar & dossier drawer
│   │   ├── bootstrap.html               # First-run setup screen when processed data is absent
│   │   ├── ranker.html                  # Personal Country Ranker & World Map view
│   │   ├── compare.html                 # 2-4 Country Head-to-Head Showdown view
│   │   ├── trends.html                  # 2019-2026 Historical Market Trajectory view
│   │   ├── analytics.html               # Job Role, Tech Stack, Degree & Remote Arbitrage Lab view
│   │   └── audit.html                   # 4-stage pipeline explorer, waterfall & quarantine inspector
│   └── static/                          # Offline-ready stylesheets, ES6 modules, and vendored libs
│       ├── css/app.css                  # Adaptive dark/light editorial design system
│       ├── js/state.js                  # URL state sync, theme switcher, API client & filter shell
│       ├── js/charts.js                 # Shared Apache ECharts registry, theme palette & formatters
│       ├── js/dossier.js                # Slide-over Country Career Dossier drawer controller
│       ├── js/page_ranker.js            # Country Ranker, bar race, world map & table controller
│       ├── js/page_compare.js           # Head-to-head comparison & sensitivity bounds controller
│       ├── js/page_trends.js            # Gap-aware 2019-2026 trajectory & YoY table controller
│       ├── js/page_analytics.js         # Analytics Lab 5-chart interactive controller
│       ├── js/page_audit.js             # Reconciliation waterfall & quarantine inspector controller
│       └── vendor/                      # Offline-vendored visualization libraries
│           ├── echarts.min.js           # Apache ECharts runtime
│           └── world.js                 # World choropleth GeoJSON map definition
└── tests/                               # Automated pytest verification suite
    ├── conftest.py                      # Shared offline test fixtures and API test client
    ├── test_domain_models.py            # Query, weight, and error model unit tests
    ├── test_pipeline_invariants.py      # Cleaning step and reconciliation invariant tests
    ├── test_storage_and_services.py     # DuckDB/Parquet parity and service aggregation tests
    └── test_web_and_cli.py              # FastAPI route, error handler, and CLI smoke tests
```

---

## Data Sources

- **Stack Overflow Annual Developer Survey (`2019–2026`):** Official public survey archives (`544,766` raw responses).
- **World Bank World Development Indicators (WDI):** `PA.NUS.PPP` (PPP conversion factor, GDP) and `PA.NUS.FCRF` (official exchange rate, LCU per US$).
- **World Happiness Report (`2011–2025`):** Historical national life-evaluation panel (Figure 2.1).
