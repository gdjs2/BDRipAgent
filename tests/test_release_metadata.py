"""Full IMDb metadata must reach release renderers without silent fallbacks."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from worker.adapters import release_runner as release


def record():
    return {
        "schema_version": release.METADATA_SCHEMA,
        "provider": release.metadata_provider(),
        "imdb_id": "tt16426418",
        "metadata": {
            "name": "Challengers",
            "year": 2024,
            "genre": "Drama | Romance",
            "rating": "7.0/10 (100 votes)",
            "imdb_url": "https://www.imdb.com/title/tt16426418/",
            "release_date": "2024-04-26",
            "plot": "A former tennis prodigy coaches her husband.",
            "poster_url": "https://images.example/poster.jpg",
        },
    }


def request(tmp_path):
    return {
        "imdb_id": "tt16426418",
        "metadata_cache": str(tmp_path / "metadata.json"),
        "metadata_provider": release.metadata_provider(),
        "metadata_timeout": 12,
        "title": "Challengers",
        "year": 2024,
    }


def progress():
    return SimpleNamespace(report=lambda *a, **k: None)


@pytest.mark.parametrize("stale", ["legacy", "provider", "id", "fields", "url", "broken"])
def test_stale_or_partial_metadata_is_refetched_and_new_cache_reused(tmp_path, monkeypatch, stale):
    body = request(tmp_path)
    saved = record()
    if stale == "legacy":
        saved.pop("schema_version")
    if stale == "provider":
        saved["provider"] = "imdbinfo 0.9.1"
    if stale == "id":
        saved["imdb_id"] = "tt0133093"
    if stale == "fields":
        saved["metadata"].pop("plot")
    if stale == "url":
        saved["metadata"]["imdb_url"] = "https://www.imdb.com/title/tt0133093/"
    path = tmp_path / "metadata.json"
    path.write_text("broken" if stale == "broken" else json.dumps(saved))
    monkeypatch.setenv("TU_TTG_TOKEN", "private-upload-token")
    monkeypatch.setenv("AGENT_TOKEN", "private-agent-token")
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(stdout=json.dumps(record()))

    monkeypatch.setattr(release.subprocess, "run", run)
    value, warnings = release.metadata(body, progress())
    assert value == record()["metadata"] and warnings == []
    assert len(calls) == 1
    argv, options = calls[0]
    assert argv[0] == sys.executable and argv[-2:] == ["--metadata", "tt16426418"]
    assert options["timeout"] == 12 and options["check"] is True
    assert not {"TU_TTG_TOKEN", "AGENT_TOKEN", "API_TOKEN", "DATABASE_URL"} & options["env"].keys()
    assert release.metadata(body, progress()) == (value, [])
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["timeout", "http", "json", "identity"])
def test_release_metadata_failure_is_retryable_and_never_cached_as_placeholders(
    tmp_path, monkeypatch, failure
):
    def run(*args, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args[0], 12)
        if failure == "http":
            raise subprocess.CalledProcessError(3, args[0], stderr="private provider body")
        if failure == "json":
            return SimpleNamespace(stdout="private provider body")
        value = record()
        value["imdb_id"] = "tt0133093"
        return SimpleNamespace(stdout=json.dumps(value))

    monkeypatch.setattr(release.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="Retry release generation") as caught:
        release.metadata(request(tmp_path), progress())
    assert "private provider body" not in str(caught.value)
    assert not (tmp_path / "metadata.json").exists()


def test_worker_and_renderer_must_share_the_same_imdb_version(tmp_path):
    body = {**request(tmp_path), "metadata_provider": "imdbinfo 0.9.1"}
    with pytest.raises(RuntimeError, match="clients differ"):
        release.metadata(body, progress())


def test_manual_jobs_without_imdb_still_allow_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(release.subprocess, "run", lambda *a, **k: pytest.fail("Manual job fetched IMDb"))
    body = {**request(tmp_path), "imdb_id": None}
    value, warnings = release.metadata(body, progress())
    assert (value["name"], value["year"]) == ("Challengers", 2024)
    assert len(warnings) == 1 and "No IMDb ID" in warnings[0]


@pytest.mark.parametrize("bad", ["Unknown", "2024", "2024-02-30", None, "broken json"])
def test_bad_date_override_cannot_hide_valid_imdb_date(tmp_path, bad):
    path = tmp_path / "date.json"
    path.write_text(
        "broken json" if bad == "broken json" else json.dumps({"imdb_id": "tt16426418", "release_date": bad})
    )
    body = {**request(tmp_path), "release_date_cache": str(path)}
    assert release.movie_release_date(body, record()["metadata"]) == (
        "2024-04-26",
        "https://www.imdb.com/title/tt16426418/",
    )
