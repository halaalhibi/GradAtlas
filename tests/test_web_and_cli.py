"""End-to-end tests for FastAPI HTML views, API endpoints, errors, and CLI."""

from fastapi.testclient import TestClient

from config import AppConfig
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