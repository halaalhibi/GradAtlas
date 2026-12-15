"""End-to-end tests for FastAPI HTML views, API endpoints, errors, and CLI."""

import duckdb
from fastapi.testclient import TestClient
import pytest

from config import AppConfig, MACRO_ASSETS, STACKOVERFLOW_ASSETS
from domain.errors import DataFetchError, IngestionInProgressError, StorageError
from pipeline import fetcher
from web.app import create_app
import cli


def test_uninitialized_workspace_renders_bootstrap_screen_without_500(tmp_path) -> None:
    app = create_app(AppConfig.for_data_dir(tmp_path))
    client = TestClient(app)

    for path in ["/", "/compare", "/trends", "/analytics", "/audit"]:
        response = client.get(path)
        assert response.status_code != 500


def test_html_views_and_api_endpoints_return_valid_payloads(api_client) -> None:
    for path in ["/", "/compare", "/trends", "/analytics", "/audit"]:
        response = api_client.get(path)
        assert response.status_code == 200

    for path in [
        "/api/v1/status",
        "/api/v1/catalog",
        "/api/v1/rankings",
        "/api/v1/trends",
        "/api/v1/analytics/roles",
        "/api/v1/analytics/languages",
        "/api/v1/analytics/experience-density",
        "/api/v1/analytics/education",
        "/api/v1/analytics/remote-arbitrage",
        "/api/v1/audit",
        "/api/v1/audit/quarantine",
    ]:
        response = api_client.get(path)
        assert response.status_code == 200, f"{path}: {response.text}"


def test_invalid_query_params_return_structured_422_without_traceback(api_client) -> None:
    response = api_client.get("/api/v1/rankings?year_start=3000")

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "validation_error"
    assert "traceback" not in response.text.lower()

    missing_country = api_client.get("/api/v1/countries/ZZZ")
    assert missing_country.status_code == 404
    assert missing_country.json()["error"]["code"] == "not_found"
    assert "traceback" not in missing_country.text.lower()


def test_cli_subcommands_audit_and_rank(ingested_container, capsys) -> None:
    data_dir = str(ingested_container.config.raw_data_dir.parent)

    audit_code = cli.main(["--data-dir", data_dir, "audit"])
    assert audit_code == 0
    assert "Run:" in capsys.readouterr().out

    rank_code = cli.main(
        ["--data-dir", data_dir, "rank", "--min-n", "1"]
    )
    assert rank_code == 0
    assert capsys.readouterr().out.strip()


def test_adversarial_http_and_cli_inputs_never_return_500_or_traceback(api_client, capsys) -> None:
    for url in [
        "/api/v1/rankings?lang=C%3BPython",
        "/api/v1/rankings?pay_weight=NaN",
        "/api/v1/rankings?pay_weight=Infinity",
        "/api/v1/compare?country=USA",
        "/api/v1/audit/quarantine?offset=99999999999999999999999",
    ]:
        resp = api_client.get(url)
        assert resp.status_code == 422
        assert "traceback" not in resp.text.lower()

    sqli = api_client.get("/api/v1/audit/quarantine?reason=%27%20OR%20%271%27%3D%271")
    assert sqli.status_code == 200
    assert "traceback" not in sqli.text.lower()

    assert cli.main(["--data-dir", "/dev/null/impossible", "fetch"]) == 1
    out1 = capsys.readouterr().err
    assert "Error:" in out1 and "Traceback" not in out1

    assert cli.main(["serve", "--port", "-5"]) == 1
    out2 = capsys.readouterr().err
    assert "Error:" in out2 and "Traceback" not in out2


def test_corrupt_processed_files_give_clean_errors(tmp_path, capsys) -> None:
    config = AppConfig.for_data_dir(tmp_path)
    config.processed_data_dir.mkdir(parents=True)
    config.duckdb_path.write_text("not a database")
    config.parquet_responses_path.write_text("not a parquet file")

    for command in ["audit", "rank"]:
        assert cli.main(["--data-dir", str(tmp_path), command]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err.startswith("Error:")

    client = TestClient(create_app(config), raise_server_exceptions=False)
    response = client.get("/api/v1/rankings")
    assert response.json()["error"]["code"] == "storage_error"


@pytest.mark.parametrize("key", ["wb_ppp", "wb_fx", "whr", "so_2024"])
def test_corrupt_raw_files_give_clean_errors(sample_raw_workspace, capsys, key) -> None:
    asset = MACRO_ASSETS.get(key) or STACKOVERFLOW_ASSETS[2024]
    (sample_raw_workspace / "raw" / asset.filename).write_bytes(b"\xff\xfejunk")

    assert cli.main(["--data-dir", str(sample_raw_workspace), "ingest"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("Error:") and "corrupt" in error


def test_selecting_every_known_language_is_a_valid_filter(api_client) -> None:
    params = [("lang", f"Language {i}") for i in range(58)]
    assert api_client.get("/api/v1/rankings", params=params).status_code == 200


def test_error_and_setup_pages_still_load_the_header_controls(api_client, tmp_path) -> None:
    setup_client = TestClient(create_app(AppConfig.for_data_dir(tmp_path / "empty")))
    for response in [api_client.get("/missing"), setup_client.get("/")]:
        assert "initChrome()" in response.text


def test_second_ingestion_is_refused_while_one_is_running(ingested_container) -> None:
    audit = ingested_container.audit
    with audit._ingestion_lock, pytest.raises(IngestionInProgressError):
        audit.run_full_ingestion()


def test_web_ingestion_only_initializes_and_never_accepts_other_sites(api_client, tmp_path) -> None:
    url = "/api/v1/admin/ingest?fetch_missing=false"
    assert api_client.post(url).status_code == 403

    fresh_client = TestClient(create_app(AppConfig.for_data_dir(tmp_path / "fresh")))
    assert fresh_client.post(url, headers={"Origin": "https://evil.example"}).status_code == 403
    assert fresh_client.post(url, headers={"Origin": "null"}).status_code == 403
    same_site = fresh_client.post(url, headers={"Origin": "http://testserver"})
    assert same_site.json()["error"]["code"] == "dataset_not_ready"


def test_responses_carry_security_headers_and_hide_server_paths(api_client, tmp_path) -> None:
    for path in ["/", "/api/v1/status", "/missing", "/static/js/state.js"]:
        headers = api_client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert api_client.head("/").status_code == 200

    empty_client = TestClient(create_app(AppConfig.for_data_dir(tmp_path / "empty")))
    for path in ["/api/v1/status", "/api/v1/rankings"]:
        assert str(tmp_path) not in empty_client.get(path).text


def test_database_waits_for_another_process_instead_of_failing(ingested_container, monkeypatch) -> None:
    real_connect = duckdb.connect
    attempts: list[str] = []

    def busy_then_free(path: str) -> duckdb.DuckDBPyConnection:
        attempts.append(path)
        if len(attempts) < 3:
            raise duckdb.IOException("Could not set lock on file: Conflicting lock is held")
        return real_connect(path)

    monkeypatch.setattr(duckdb, "connect", busy_then_free)
    assert ingested_container.repo.get_latest_audit_run() is not None

    def always_busy(path: str) -> None:
        raise duckdb.IOException("Could not set lock on file: Conflicting lock is held")

    monkeypatch.setattr(duckdb, "connect", always_busy)
    monkeypatch.setattr("storage.duckdb_repo._LOCK_WAIT_SECONDS", 0.2)
    with pytest.raises(StorageError, match="in use by another process"):
        ingested_container.repo.get_latest_audit_run()


def test_interrupting_fetch_stops_the_remaining_downloads(tmp_path, monkeypatch) -> None:
    started: list[str] = []

    def fake_download(url, destination, timeout_seconds, cancelled=None) -> None:
        started.append(url)
        if len(started) > 1:
            assert cancelled.wait(timeout=10)
            raise DataFetchError("cancelled")
        destination.write_bytes(b"data")

    def interrupt(_result) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(fetcher, "_stream_download", fake_download)
    with pytest.raises(KeyboardInterrupt):
        fetcher.fetch_all_datasets(tmp_path, max_workers=2, on_progress=interrupt)

    assert len(started) < len(fetcher.select_assets())
    assert not list(tmp_path.glob("*.part"))


def test_static_files_are_revalidated_so_updates_never_mix_modules(api_client) -> None:
    first = api_client.get("/static/js/state.js")
    assert first.headers["cache-control"] == "no-cache"
    second = api_client.get("/static/js/state.js", headers={"If-None-Match": first.headers["etag"]})
    assert second.status_code == 304


def test_rankings_accept_a_home_country_and_reject_malformed_ones(api_client) -> None:
    with_home = api_client.get("/api/v1/rankings?min_n=1&home=GBR").json()
    assert with_home["home"]["country_iso"] == "GBR"
    assert "home" not in api_client.get("/api/v1/rankings?min_n=1").json()
    for bad in ["GBRX", "G1R", "%3Cs%3E"]:
        assert api_client.get(f"/api/v1/rankings?home={bad}").status_code == 422
