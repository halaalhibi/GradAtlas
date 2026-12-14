# GradAtlas

> Post-graduation global career, job-role, and purchasing-power decision platform built on auditable cleaning of **544,766** multi-year developer survey responses (`2019–2026`), World Bank WDI macroeconomic indicators, and the World Happiness Report (`2011–2025`).

## Overview

GradAtlas helps graduating software and data engineers evaluate two connected career decisions:

1. **Where to work (`/`, `/compare`, `/trends`):** Filter by target job role, tech stack (`ANY` / `ALL` matching), experience stage, degree, work mode, and year window, then rank countries on a weighted `0–100` composite score balancing **Purchasing-Power Parity (PPP) or Nominal USD pay**, **Quality of Life (World Happiness)**, **local developer market demand**, and **remote flexibility**.
2. **Which job role, stack, and degree to target (`/analytics`):** Inspect entry-level hiring share versus compensation across 14 canonical job roles, programming language quadrants, 2D experience-by-salary density heatmaps (`p25`/`p50`/`p75`), degree payoff (`Bachelor's` vs. `Master's` vs. `Doctoral` vs. `Self-Taught`), and within-country local vs. remote salary arbitrage.
3. **Glass-box data governance (`/audit`):** Every row is conserved (`kept + replays + quarantined == raw`), outliers are flagged as `NaN` rather than zero-filled, omitted survey questions (`2020–2021` `RemoteWork`) remain honest `null` gaps with missing-data sensitivity bounds, and every quarantined raw record is searchable through DuckDB.

See [CLEANING_REPORT.md](CLEANING_REPORT.md) for the complete step-by-step data-cleaning report, per-year reconciliation table, and 16 real-world dirty-data fixes.

---

## Architecture & Tech Stack

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **ETL & Cleaning** | **Python 3.13 + Pandas + NumPy** | Vectorized 6-stage `CleaningStep` pipeline (`pipeline/`), currency/FX recovery, ISO-3 harmonization, `many_to_one` macro join validation |
| **Relational DB** | **DuckDB (`data/processed/gradatlas.duckdb`)** | ACID persistence of `clean_responses`, `audit_runs`, `quarantine_rows`, and `country_indicators` with primary-key integrity |
| **Columnar Store** | **Parquet (Zstd) + Polars (`storage/parquet_store.py`)** | `9.45 MB` Zstd-compressed `clean_responses.parquet` (`112×` smaller than `1.06 GB` raw files) with lazy row-predicate & column projection pushdown |
| **Services** | **Vectorized Pandas + NumPy (`services/`)** | Country ranking, career dossiers, 2–4 country comparison & sensitivity bounds, 2019–2026 trends, role/stack/degree/arbitrage analytics |
| **Web & API** | **FastAPI + Uvicorn + Jinja2 + Apache ECharts** | 5 HTML views, 15 typed `/api/v1/*` JSON/CSV endpoints, OpenAPI `/docs`, offline-vendored Apache ECharts + world map |

---

## Quickstart

### 1. Create Environment & Install Dependencies
```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install duckdb fastapi httpx jinja2 numpy openpyxl pandas polars pyarrow "uvicorn[standard]" pytest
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
pytest
```

---

## Web Views & REST API

| View / Endpoint | Description |
| :--- | :--- |
| `/` | Personal Country Ranker, World Map, Nominal vs. PPP Reality Check, Country Career Dossier drawer, and transparent suppression panels |
| `/compare` | 2–4 Country Head-to-Head Showdown with career pay curves (IQR ribbons), role/stack shares, and remote missing-data sensitivity bounds |
| `/trends` | 2019–2026 Historical Market Trajectory with explicit `null` coverage gaps (`2020–2021` `RemoteWork`) and year-over-year table |
| `/analytics` | Job Role Decision Matrix, Tech Stack Quadrant, Experience × Salary Density Heatmap, Degree Payoff, and Remote Arbitrage |
| `/audit` | 4-Stage Pipeline Explorer, Row Reconciliation Waterfall, Per-Year Audit Ledger, and searchable DuckDB Quarantine Inspector |
| `/api/v1/*` | `/status`, `/catalog`, `/rankings`, `/rankings/export.csv`, `/countries/{iso}`, `/compare`, `/trends`, `/analytics/{roles,languages,experience-density,education,remote-arbitrage}`, `/audit`, `/audit/quarantine`, `POST /admin/ingest` |

---

## Data Sources

- **Stack Overflow Annual Developer Survey (`2019–2026`):** Official public survey archives (`544,766` raw responses).
- **World Bank World Development Indicators (WDI):** `PA.NUS.PPP` (PPP conversion factor, GDP) and `PA.NUS.FCRF` (official exchange rate, LCU per US$).
- **World Happiness Report (`2011–2025`):** Historical national life-evaluation panel (Figure 2.1).
