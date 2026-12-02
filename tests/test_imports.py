"""Structural guarantees: stdlib-only core, lazy optional integrations, version sync."""

from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

from agent_evals import __version__
from helpers import REPO_ROOT

CORE_ROOT = REPO_ROOT / "src" / "agent_evals"


def _import_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_core_imports_only_stdlib_and_itself() -> None:
    allowed = set(sys.stdlib_module_names) | {"agent_evals", "__future__"}
    offenders: dict[str, set[str]] = {}
    for path in sorted(CORE_ROOT.rglob("*.py")):
        external = _import_roots(path) - allowed
        if external:
            offenders[str(path.relative_to(REPO_ROOT))] = external
    assert offenders == {}, f"third-party imports found in core: {offenders}"


def test_core_import_does_not_load_optional_integration() -> None:
    code = (
        "import sys; import agent_evals; "
        "assert 'agent_evals.integrations.openai' not in sys.modules, 'optional integration loaded'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__


def test_public_api_exports() -> None:
    import agent_evals

    for name in agent_evals.__all__:
        assert hasattr(agent_evals, name), f"missing export: {name}"