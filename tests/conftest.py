"""Pytest shared fixtures for isolated temporary datasets, DuckDB/Parquet stores, and FastAPI TestClient."""

from pathlib import Path
import pytest


@pytest.fixture
def sample_raw_workspace(tmp_path: Path) -> Path:
    """Build deterministic multi-year raw Stack Overflow, World Bank, and World Happiness fixtures in `tmp_path`."""
    pass


@pytest.fixture
def ingested_container(sample_raw_workspace: Path) -> object:
    """Run full ETL ingestion over `sample_raw_workspace` and return a wired `ServiceContainer`."""
    pass


@pytest.fixture
def api_client(ingested_container: object) -> object:
    """Return a FastAPI `TestClient` wired against the isolated `ingested_container`."""
    pass
