"""Unit tests for the concurrent, atomic dataset fetcher (no real network: the download is replaced)."""

from pathlib import Path

import pytest

from config import RemoteAsset
from domain.errors import DataFetchError
from pipeline import fetcher

ASSET = RemoteAsset(key="demo", filename="demo.csv", url="https://example.test/demo.csv", description="demo")


def test_compute_sha256_matches_known_digest(tmp_path: Path) -> None:
    path = tmp_path / "hello.txt"
    path.write_bytes(b"hello")
    assert fetcher.compute_sha256(path) == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )


def test_download_writes_file_atomically(tmp_path: Path, monkeypatch) -> None:
    def fake_download(url: str, destination: Path, timeout_seconds: float) -> None:
        destination.write_text("a,b\n1,2\n")

    monkeypatch.setattr(fetcher, "_stream_download", fake_download)
    result = fetcher.download_single_asset(ASSET, tmp_path)
    assert result.cached is False
    assert result.path.read_text() == "a,b\n1,2\n"
    assert not (tmp_path / "demo.csv.part").exists()


def test_download_uses_cache_unless_forced(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "demo.csv").write_text("old")
    calls: list[str] = []

    def fake_download(url: str, destination: Path, timeout_seconds: float) -> None:
        calls.append(url)
        destination.write_text("new")

    monkeypatch.setattr(fetcher, "_stream_download", fake_download)
    assert fetcher.download_single_asset(ASSET, tmp_path).cached is True
    assert calls == []
    assert fetcher.download_single_asset(ASSET, tmp_path, force=True).path.read_text() == "new"


def test_failed_download_raises_and_leaves_no_part_file(tmp_path: Path, monkeypatch) -> None:
    def broken_download(url: str, destination: Path, timeout_seconds: float) -> None:
        destination.write_text("half")
        raise ConnectionError("network down")

    monkeypatch.setattr(fetcher, "_stream_download", broken_download)
    with pytest.raises(DataFetchError):
        fetcher.download_single_asset(ASSET, tmp_path)
    assert not (tmp_path / "demo.csv").exists()
    assert not (tmp_path / "demo.csv.part").exists()


def test_fetch_all_downloads_selected_years_and_writes_manifest(tmp_path: Path, monkeypatch) -> None:
    def fake_download(url: str, destination: Path, timeout_seconds: float) -> None:
        destination.write_text(url)

    monkeypatch.setattr(fetcher, "_stream_download", fake_download)
    results = fetcher.fetch_all_datasets(tmp_path, years=(2024,))
    keys = {r.key for r in results}
    assert keys == {"so_2024", "wb_ppp", "wb_fx", "whr"}
    assert (tmp_path / fetcher.MANIFEST_FILENAME).exists()


def test_fetch_all_rejects_unknown_year(tmp_path: Path) -> None:
    with pytest.raises(DataFetchError):
        fetcher.fetch_all_datasets(tmp_path, years=(1999,))
