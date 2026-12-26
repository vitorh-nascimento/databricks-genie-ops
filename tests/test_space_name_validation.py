"""O nome de um space nunca pode apontar para fora de spaces/ (loader, deploy, CLI e API)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from genieops.cli import app
from genieops.deployer import deploy_space
from genieops.docs_generator import generate_docs
from genieops.loader import (
    InvalidSpaceNameError,
    init_space_scaffold,
    list_spaces,
    load_space,
    save_space,
)
from genieops.web_api import create_app
from tests.conftest import REPO_ROOT

INVALID_NAMES = [
    "",
    ".",
    "..",
    "../fora",
    "..\\fora",
    "sub/space",
    "sub\\space",
    "/fora",
    "\\fora",
    "C:\\fora",
    "C:fora",
    "\\\\servidor\\pasta",
    "space:fluxo",
    "space\x00",
    "space.",
    "space ",
    "NUL",
    "con",
    "nul.txt",
    "COM1",
    "LPT9.yaml",
]


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    """Raiz com um space válido e uma pasta com o mesmo formato fora de spaces/."""
    root = tmp_path / "projeto"
    shutil.copytree(REPO_ROOT / "spaces" / "exemplo_vendas", root / "spaces" / "exemplo_vendas")
    shutil.copytree(REPO_ROOT / "spaces" / "exemplo_vendas", root / "fora")
    return root


def _snapshot(root: Path) -> set[Path]:
    return set(root.rglob("*"))


@pytest.mark.parametrize("name", INVALID_NAMES)
def test_loader_rejects_invalid_names(workspace: Path, exemplo_bundle, name: str) -> None:
    before = _snapshot(workspace.parent)

    with pytest.raises(InvalidSpaceNameError):
        load_space(name, base_dir=workspace)
    with pytest.raises(InvalidSpaceNameError):
        init_space_scaffold(name, base_dir=workspace, overwrite=True)

    exemplo_bundle.root_dir = None
    exemplo_bundle.space.name = name
    with pytest.raises(InvalidSpaceNameError):
        save_space(exemplo_bundle, base_dir=workspace)

    assert _snapshot(workspace.parent) == before


@pytest.mark.parametrize("name", ["exemplo_vendas", "vendas-2026", "Área Comercial", "v1.2", "console"])
def test_loader_accepts_regular_names(tmp_path: Path, name: str) -> None:
    dest = init_space_scaffold(name, base_dir=tmp_path)
    assert dest == tmp_path / "spaces" / name
    assert load_space(name, base_dir=tmp_path).space.name == name
    assert list_spaces(base_dir=tmp_path) == [name]


def test_link_leaving_spaces_is_rejected_and_not_listed(workspace: Path) -> None:
    link = workspace / "spaces" / "atalho"
    if sys.platform == "win32":
        import _winapi  # junção: ao contrário do link simbólico, não exige privilégio

        _winapi.CreateJunction(str(workspace / "fora"), str(link))
    else:
        link.symlink_to(workspace / "fora", target_is_directory=True)

    with pytest.raises(InvalidSpaceNameError):
        load_space("atalho", base_dir=workspace)
    assert list_spaces(base_dir=workspace) == ["exemplo_vendas"]


def test_name_declared_in_yaml_is_validated_before_building_paths(
    workspace: Path, monkeypatch, mock_client_factory
) -> None:
    """O `name` de space.yaml pode diferir do nome da pasta e também compõe caminhos."""
    monkeypatch.chdir(workspace)
    client, runner = mock_client_factory(lambda cmd: pytest.fail("não deveria chamar a CLI"))
    bundle = load_space("exemplo_vendas", base_dir=workspace)
    bundle.space.name = "../../fora"
    before = _snapshot(workspace.parent)

    with pytest.raises(InvalidSpaceNameError):
        deploy_space(bundle, env_name="dev", client=client, base_dir=workspace, dry_run=True)
    bundle.root_dir = None
    with pytest.raises(InvalidSpaceNameError):
        generate_docs(bundle)

    assert runner.calls == []
    assert _snapshot(workspace.parent) == before


@pytest.mark.parametrize("name", ["../fora", "..\\fora", "NUL"])
@pytest.mark.parametrize("command", ["init", "lint", "compile", "docs"])
def test_cli_rejects_invalid_names(workspace: Path, monkeypatch, command: str, name: str) -> None:
    monkeypatch.chdir(workspace)
    before = _snapshot(workspace.parent)

    result = CliRunner().invoke(app, [command, name])

    assert result.exit_code == 1
    assert "Nome de space inválido" in result.output
    assert _snapshot(workspace.parent) == before


def test_cli_pull_with_unusable_remote_title_asks_for_name(tmp_path: Path, monkeypatch) -> None:
    class FakeClient:
        def get_space(self, space_id: str, include_serialized_space: bool = False) -> dict:
            return {"title": "Vendas/Norte", "serialized_space": '{"version": 2}'}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("genieops.cli._build_client", lambda **_: FakeClient())

    result = CliRunner().invoke(app, ["pull", "abc", "--profile", "teste"])

    assert result.exit_code == 1
    assert "--name" in result.output
    assert _snapshot(tmp_path) == set()


@pytest.mark.parametrize("encoded", ["..%5Cfora", "C:%5Cfora", "NUL", "exemplo_vendas."])
def test_api_rejects_invalid_names(workspace: Path, tmp_path: Path, encoded: str) -> None:
    client = TestClient(create_app(base_dir=workspace, history_db_path=tmp_path / "history.db"))

    for suffix in ("", "/lint", "/runs", "/diagnose"):
        assert client.get(f"/api/spaces/{encoded}{suffix}").status_code == 400

    assert client.get("/api/spaces/exemplo_vendas").status_code == 200
    assert client.get("/api/spaces/nao_existe").status_code == 404
