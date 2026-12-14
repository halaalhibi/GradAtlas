"""Concurrent, atomic dataset downloader with SHA-256 checksum logging."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
from threading import Event

from config import MACRO_ASSETS, RAW_DATA_DIR, STACKOVERFLOW_ASSETS, RemoteAsset
from domain.errors import DataFetchError

CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB
MANIFEST_FILENAME = "fetch_manifest.json"
USER_AGENT = "GradAtlas/0.1"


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
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stream_download(
    url: str,
    destination: Path,
    timeout_seconds: float,
    cancelled: Event | None = None,
) -> None:
    """Stream `url` into `destination` chunk by chunk (kept separate so tests can replace it)."""
    import httpx  # imported here so the rest of the module works without network libraries

    headers = {"User-Agent": USER_AGENT}
    with httpx.stream(
        "GET",
        url,
        headers=headers,
        timeout=timeout_seconds,
        follow_redirects=True,
    ) as response:
        response.raise_for_status()
        with destination.open("wb") as handle:
            for chunk in response.iter_bytes(CHUNK_SIZE_BYTES):
                if cancelled is not None and cancelled.is_set():
                    raise DataFetchError(f"Download cancelled: {url}")
                handle.write(chunk)


def download_single_asset(
    asset: RemoteAsset,
    target_dir: Path,
    *,
    force: bool = False,
    timeout_seconds: float = 180.0,
    cancelled: Event | None = None,
) -> FetchResult:
    """Download a single upstream dataset atomically via a temporary `.part` file."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    final_path = target_dir / asset.filename

    # 1) Cache hit: the file is already on disk and non-empty -> do not download again.
    if final_path.exists() and final_path.stat().st_size > 0 and not force:
        return FetchResult(
            key=asset.key,
            path=final_path,
            bytes_size=final_path.stat().st_size,
            sha256=compute_sha256(final_path),
            cached=True,
        )

    # 2) Download into `<name>.part` first, so a crash never leaves a half file with the real name.
    part_path = target_dir / f"{asset.filename}.part"
    try:
        _stream_download(asset.url, part_path, timeout_seconds, cancelled)
        if not part_path.exists() or part_path.stat().st_size == 0:
            raise DataFetchError(f"Downloaded file for '{asset.key}' is empty: {asset.url}")
        os.replace(part_path, final_path)  # atomic rename on the same disk
    except DataFetchError:
        part_path.unlink(missing_ok=True)
        raise
    except Exception as exc:  # network errors, HTTP 4xx/5xx, disk errors
        part_path.unlink(missing_ok=True)
        raise DataFetchError(f"Failed to download '{asset.key}' from {asset.url}: {exc}") from exc

    return FetchResult(
        key=asset.key,
        path=final_path,
        bytes_size=final_path.stat().st_size,
        sha256=compute_sha256(final_path),
        cached=False,
    )


def select_assets(years: tuple[int, ...] | None = None) -> list[RemoteAsset]:
    """Return the Stack Overflow assets for `years` (all years if None) plus every macro asset."""
    if years is None:
        survey_assets = list(STACKOVERFLOW_ASSETS.values())
    else:
        unknown = sorted(set(years) - set(STACKOVERFLOW_ASSETS))
        if unknown:
            raise DataFetchError(f"No Stack Overflow survey configured for years: {unknown}")
        survey_assets = [STACKOVERFLOW_ASSETS[year] for year in sorted(set(years))]
    return survey_assets + list(MACRO_ASSETS.values())


def write_fetch_manifest(results: list[FetchResult], target_dir: Path) -> Path:
    """Write a JSON log of every fetched file (name, size, SHA-256) so the raw data is auditable."""
    manifest_path = Path(target_dir) / MANIFEST_FILENAME
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "files": [
            {
                "key": result.key,
                "filename": result.path.name,
                "bytes": result.bytes_size,
                "sha256": result.sha256,
                "cached": result.cached,
            }
            for result in sorted(results, key=lambda r: r.key)
        ],
    }
    manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return manifest_path


def fetch_all_datasets(
    target_dir: Path = RAW_DATA_DIR,
    *,
    years: tuple[int, ...] | None = None,
    force: bool = False,
    max_workers: int = 4,
    on_progress: Callable[[FetchResult], None] | None = None,
) -> list[FetchResult]:
    """Download all required Stack Overflow, World Bank, and World Happiness datasets concurrently."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    assets = select_assets(years)

    results: list[FetchResult] = []
    failures: list[str] = []
    cancelled = Event()
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = {
            pool.submit(
                download_single_asset, asset, target_dir, force=force, cancelled=cancelled
            ): asset
            for asset in assets
        }
        try:
            for future in as_completed(futures):
                asset = futures[future]
                try:
                    result = future.result()
                except DataFetchError as exc:
                    failures.append(f"{asset.key}: {exc}")
                    continue
                results.append(result)
                if on_progress is not None:
                    on_progress(result)
        except BaseException:
            # Ctrl+C: leaving the `with` block waits for workers, so stop them instead of finishing ~1 GB.
            cancelled.set()
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    results.sort(key=lambda r: r.key)
    write_fetch_manifest(results, target_dir)

    if failures:
        raise DataFetchError(
            f"{len(failures)} of {len(assets)} downloads failed: " + "; ".join(failures)
        )
    return results
