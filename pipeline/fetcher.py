"""Concurrent, atomic dataset downloader with SHA-256 checksum logging."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config import RAW_DATA_DIR, RemoteAsset


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Metadata recorded for a downloaded or cached raw dataset file."""

    key: str
    path: Path
    bytes_size: int
    sha256: str
    cached: bool


def compute_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of a file on disk using streaming chunks."""
    pass


def download_single_asset(
    asset: RemoteAsset,
    target_dir: Path,
    *,
    force: bool = False,
    timeout_seconds: float = 180.0,
) -> FetchResult:
    """Download a single upstream dataset atomically via a temporary `.part` file."""
    pass


def fetch_all_datasets(
    target_dir: Path = RAW_DATA_DIR,
    *,
    years: tuple[int, ...] | None = None,
    force: bool = False,
    max_workers: int = 4,
    on_progress: Callable[[FetchResult], None] | None = None,
) -> list[FetchResult]:
    """Download all required Stack Overflow, World Bank, and World Happiness datasets concurrently."""
    pass
