"""Token do painel web: exigido fora do computador local e verificado em /api/*."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from genieops.cli import app as cli_app
from genieops.web_api import create_app
from tests.conftest import REPO_ROOT

TOKEN_ENV = "GENIEOPS_WEB_TOKEN"
TOKEN = "token-de-teste"
SPACE_URL = "/api/spaces/exemplo_vendas"


@pytest.fixture()
def served(monkeypatch) -> list[dict]:
    """Substitui o uvicorn e o navegador; devolve os parâmetros de cada inicialização."""
    calls: list[dict] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: calls.append(kwargs))
    monkeypatch.setattr("webbrowser.open", lambda url: calls.append({"browser": url}))
    return calls


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(base_dir=REPO_ROOT, history_db_path=tmp_path / "history.db"))


@pytest.mark.parametrize("args", [[], ["--host", "localhost"], ["--host", "127.0.0.2"], ["--host", "::1"]])
def test_serve_on_loopback_needs_no_token(served: list[dict], args: list[str]) -> None:
    result = CliRunner().invoke(cli_app, ["serve", "--no-browser", *args])

    assert result.exit_code == 0, result.output
    assert served == [{"host": args[1] if args else "127.0.0.1", "port": 8765, "log_level": "info"}]


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "", "0", "192.168.0.10", "painel.exemplo.com"])
@pytest.mark.parametrize("token", [None, "   "])
def test_serve_exposed_without_token_is_refused(
    served: list[dict], monkeypatch, host: str, token: str | None
) -> None:
    if token is not None:
        monkeypatch.setenv(TOKEN_ENV, token)

    result = CliRunner().invoke(cli_app, ["serve", "--host", host])

    assert result.exit_code == 1
    assert TOKEN_ENV in result.output
    assert served == []


def test_serve_exposed_with_token_starts_without_printing_it(served: list[dict], monkeypatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)

    result = CliRunner().invoke(cli_app, ["serve", "--host", "0.0.0.0", "--no-browser"])

    assert result.exit_code == 0, result.output
    assert served[0]["host"] == "0.0.0.0"
    assert TOKEN not in result.output


def test_api_without_configured_token_stays_open(tmp_path: Path) -> None:
    assert _client(tmp_path).get(SPACE_URL).status_code == 200


@pytest.mark.parametrize(
    "authorization",
    [None, "Bearer errado", "Bearer", "Bearer ", f"Basic {TOKEN}", TOKEN, "Bearer tokén".encode()],
)
def test_api_with_token_refuses_missing_or_wrong_credentials(
    tmp_path: Path, monkeypatch, authorization: str | bytes | None
) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    client = _client(tmp_path)
    headers = {} if authorization is None else {"Authorization": authorization}

    for path in ("/api/health", "/api/spaces", SPACE_URL, f"{SPACE_URL}/runs", "/api/rota-inexistente"):
        response = client.get(path, headers=headers)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
    stream = client.post(f"{SPACE_URL}/agent/stream", json={"question": "Oi?"}, headers=headers)
    assert stream.status_code == 401
    assert client.post(f"{SPACE_URL}/benchmark/offline", json={}, headers=headers).status_code == 401


def test_api_with_correct_token_works_including_stream(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    client = _client(tmp_path)
    headers = {"Authorization": f"Bearer {TOKEN}"}

    assert client.get(SPACE_URL, headers=headers).status_code == 200
    stream = client.post(f"{SPACE_URL}/agent/stream", json={"question": "Oi?"}, headers=headers)
    assert stream.status_code == 200
    assert "event: judge.verdict" in stream.text


def test_page_and_cors_preflight_do_not_need_token(tmp_path: Path, monkeypatch) -> None:
    """A página precisa abrir para pedir o token, e o preflight nunca leva Authorization."""
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    client = _client(tmp_path)
    origin = {"Origin": "http://localhost:5765"}

    assert client.get("/").status_code == 200
    preflight = client.options(
        "/api/spaces",
        headers={
            **origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.status_code == 200
    refused = client.get("/api/spaces", headers=origin)
    assert refused.status_code == 401
    assert refused.headers["access-control-allow-origin"] == origin["Origin"]
