"""Release identity must agree across independently built services."""

import json
import tomllib
from pathlib import Path

from fastapi.testclient import TestClient
from packaging.version import Version

from shared import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_release_metadata_agrees():
    expected = Version(__version__)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    assert Version(project["project"]["version"]) == expected
    package = next(p for p in lock["package"] if p["name"] == "bdripagent")
    assert Version(package["version"]) == expected
    for folder in ("frontend", "ptgen", "douban-browser"):
        manifest = json.loads((ROOT / folder / "package.json").read_text())
        lock = json.loads((ROOT / folder / "package-lock.json").read_text())
        assert Version(manifest["version"]) == expected
        assert lock["version"] == manifest["version"]
        assert lock["packages"][""]["version"] == manifest["version"]


def test_api_reports_release_version(client):
    assert client.get("/health").json() == {"status": "ok", "version": __version__}
    assert client.get("/openapi.json").json()["info"]["version"] == __version__


def test_agent_reports_release_version():
    from agent.main import app

    with TestClient(app) as client:
        assert client.get("/health").json()["version"] == __version__
        assert client.get("/openapi.json").json()["info"]["version"] == __version__
