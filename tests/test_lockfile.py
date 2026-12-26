"""requirements-dev.lock precisa acompanhar as dependências declaradas em pyproject.toml."""

from __future__ import annotations

import re
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from tests.conftest import REPO_ROOT


def test_lockfile_satisfies_declared_dependencies() -> None:
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = [*project["dependencies"], *project["optional-dependencies"]["dev"]]
    lock = (REPO_ROOT / "requirements-dev.lock").read_text(encoding="utf-8")
    pinned = {
        canonicalize_name(name): version
        for name, version in re.findall(r"^([A-Za-z0-9._-]+)==([^\s;\\]+)", lock, re.MULTILINE)
    }

    outdated = [
        spec
        for spec in declared
        if not (req := Requirement(spec)).specifier.contains(pinned.get(canonicalize_name(req.name), "0"))
    ]
    assert not outdated, f"Atualize requirements-dev.lock (comando no README): {outdated}"
