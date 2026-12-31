"""
Packaging invariants.

Both of these were real: __init__.py said 4.3.3 while pyproject and PyPI said
4.4.0, and `pip install -e ".[dev]"` produced a suite that could not fully pass
because the BigQuery tests need an extra that dev did not pull.
"""

import importlib.metadata as md
import tomllib
from pathlib import Path

import pytest

import sdc_agents

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _pyproject():
    with PYPROJECT.open("rb") as f:
        return tomllib.load(f)


def test_version_matches_the_installed_distribution():
    assert sdc_agents.__version__ == md.version("sdc-agents")


def test_version_matches_pyproject():
    """pyproject is the source of truth; __init__ derives from the install."""
    assert sdc_agents.__version__ == _pyproject()["project"]["version"]


def test_version_is_not_hardcoded_in_init():
    """
    A literal here is how the drift happened. It must be derived so the two
    cannot disagree again.
    """
    src = (Path(sdc_agents.__file__)).read_text()
    assert "importlib.metadata" in src, "__version__ must be derived, not written out"
    assert '__version__ = "4' not in src, "__version__ is hardcoded again"


def test_dev_extra_can_run_the_whole_suite():
    """The BigQuery introspection tests are in the suite, so dev must cover them."""
    dev = _pyproject()["project"]["optional-dependencies"]["dev"]
    assert any(
        "bigquery" in d for d in dev
    ), 'pip install -e ".[dev]" must be able to run every test'


def test_bigquery_is_actually_importable():
    pytest.importorskip("google.cloud.bigquery")


def test_server_json_matches_the_version_and_the_toolsets():
    import json

    from sdc_agents.manifest import TOOLSETS

    server = json.loads((PYPROJECT.parent / "server.json").read_text())
    version = _pyproject()["project"]["version"]
    assert server["version"] == version
    (package,) = server["packages"]
    assert package["identifier"] == "sdc-agents" and package["version"] == version
    choices = package["packageArguments"][1]["choices"]
    assert choices == sorted(TOOLSETS)
    # The registry reads this line in the package's description to know who owns the name.
    assert f"mcp-name: {server['name']}" in (PYPROJECT.parent / "README.md").read_text()


def test_the_manifests_ship_in_the_wheel():
    from importlib import resources

    from sdc_agents.manifest import TOOLSETS

    for name in TOOLSETS:
        assert resources.files("sdc_agents.manifests").joinpath(f"{name}.json").is_file()


def test_no_toolbox_extra():
    assert "toolbox" not in _pyproject()["project"]["optional-dependencies"]
