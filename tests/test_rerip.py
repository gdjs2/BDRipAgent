"""Creation-only release markers stay job-local through retries and shared renaming."""

import pytest
import yaml
from sqlalchemy import select

from shared.db import session
from shared.models import MovieJob, Task, TrackSelection
from shared.naming import release_name
from shared.paths import MAX_RELEASE_NAME_BYTES
from tests.conftest import gate
from tests.test_imdb import imdb_provider as imdb_provider_fixture
from tests.test_validation_lifecycle import run_stage
from worker.adapters.release_runner import display_release_name, release_heading

imdb_provider = imdb_provider_fixture


@pytest.mark.parametrize(
    "codec,resolution,hdr", [("x264", "1080p", None), ("x265", "1080p", None), ("x265", "2160p", "DV.HDR")]
)
def test_marker_follows_year_without_changing_title_or_other_tokens(codec, resolution, hdr):
    audio = [{"codec": "DTS-HD MA", "channels": 6, "channel_layout": "5.1"}]
    normal = release_name(
        "Class of 1999 2", 1994, codec, audio, resolution_class=resolution, dynamic_range=hdr
    )
    marked = release_name(
        "Class of 1999 2", 1994, codec, audio, resolution_class=resolution, dynamic_range=hdr, rerip=True
    )
    assert marked == normal.replace(".1994.", ".1994.RERIP.")
    display = display_release_name(marked)
    assert display.startswith("Class of 1999 2 1994 RERIP ") and "MA 5.1" in display
    assert release_heading(display).startswith(
        "[b][size=3][color=#ff0000]Class of 1999 2[/color] 1994 RERIP "
    )
    assert release_name("RERIP Movie", 2026, codec).startswith("RERIP.Movie.2026.1080p.")
    assert release_name("RERIP Movie", 2026, codec, rerip=True).startswith("RERIP.Movie.2026.RERIP.1080p.")


@pytest.mark.parametrize("codec", ["x264", "x265"])
def test_marker_is_included_in_release_path_length_budget(codec):
    overhead = len(release_name("A", 2026, codec, rerip=True)) - 1
    title = "A" * (MAX_RELEASE_NAME_BYTES - overhead)
    assert len(release_name(title, 2026, codec, rerip=True)) == MAX_RELEASE_NAME_BYTES
    with pytest.raises(ValueError, match="too long"):
        release_name(title + "A", 2026, codec, rerip=True)


def create(client, environment, **values):
    source = environment.source_root / "Movie.mkv"
    if not source.exists():
        source.write_bytes(b"fixture")
    response = client.post(
        "/api/jobs", json={"source_path": "Movie.mkv", "title": "Movie", "year": 2026, **values}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_default_and_pair_creation_persist_without_inheriting_same_source(client, environment):
    original = create(client, environment)
    marked = create(client, environment, rerip=True)
    another = create(client, environment)
    assert original["rerip"] is another["rerip"] is False
    assert marked["rerip"] is True and ".2026.RERIP.1080p." in marked["release_name"]
    assert original["release_name"] == another["release_name"]
    assert original["analysis"] == marked["analysis"]
    assert original["title"] == marked["title"] == "Movie"
    assert original["source_path"] == marked["source_path"]
    pair = client.post(
        "/api/jobs/pair", json={"source_path": "Movie.mkv", "title": "Movie", "year": 2026, "rerip": True}
    )
    assert pair.status_code == 201, pair.text
    for job in [marked, *pair.json()]:
        assert job["rerip"] is True and ".2026.RERIP.1080p." in job["release_name"]
        assert client.get(f"/api/jobs/{job['id']}").json()["rerip"] is True
        manifest = yaml.safe_load((environment.workspace_root / job["id"] / "manifest.yaml").read_text())
        assert manifest["job"]["rerip"] is True and manifest["job"]["release_name"] == job["release_name"]
    assert client.patch(f"/api/jobs/{original['id']}", json={"rerip": True}).status_code == 405


@pytest.mark.parametrize("route", ["/api/jobs", "/api/jobs/pair"])
@pytest.mark.parametrize("value", [0, 1, "true", "false", None, [], {}])
def test_creation_rejects_non_boolean_markers(client, environment, route, value):
    (environment.source_root / "Movie.mkv").write_bytes(b"fixture")
    response = client.post(
        route, json={"source_path": "Movie.mkv", "title": "Movie", "year": 2026, "rerip": value}
    )
    assert response.status_code == 422


def test_manual_and_imdb_preview_share_naming_without_changing_metadata_cache(
    client, environment, imdb_provider
):
    metadata = client.get("/api/metadata/imdb", params={"imdb_id": "tt0133093"}).json()
    for title, year, identity in [
        ("1917", 2019, {}),
        (metadata["title"], metadata["year"], {"imdb_id": metadata["imdb_id"]}),
    ]:
        for resolution, profile in [("1080p", "x265-live"), ("2160p", "x265-uhd")]:
            preview = client.post(
                "/api/metadata/release-names",
                json={
                    "title": title,
                    "year": year,
                    "codecs": ["x265"],
                    "resolution_class": resolution,
                    "rerip": True,
                },
            )
            assert preview.status_code == 200, preview.text
            job = create(
                client, environment, title=title, year=year, analysis_profile=profile, rerip=True, **identity
            )
            assert preview.json()["filenames"]["x265"] == job["release_name"] + ".mkv"
    assert client.get("/api/metadata/imdb", params={"imdb_id": "tt0133093"}).json() == metadata
    assert len(imdb_provider[1]) == 1
    client.headers.clear()
    assert (
        client.post(
            "/api/metadata/release-names", json={"title": "Movie", "year": 2026, "codecs": ["x264"]}
        ).status_code
        == 401
    )


def test_title_changes_keep_each_variant_marker_and_new_jobs_do_not_inherit_it(
    client, environment, imdb_provider
):
    first = create(client, environment, title="The Matrix", year=1999, imdb_id="tt0133093", rerip=True)
    second = create(
        client, environment, title="The Matrix", year=1999, imdb_id="tt0133093", analysis_profile="x264-live"
    )
    for job in (first, second):
        gate(job["id"], "ENCODING")
    changed = client.patch(f"/api/jobs/{first['id']}/title", json={"title": "Matrix"})
    assert changed.status_code == 200, changed.text
    for original in (first, second):
        job = client.get(f"/api/jobs/{original['id']}").json()
        assert job["title"] == "Matrix" and job["rerip"] is original["rerip"]
        assert (".1999.RERIP." in job["release_name"]) is original["rerip"]
    third = create(client, environment, title="The Matrix", year=1999, imdb_id="tt0133093")
    assert third["title"] == "Matrix" and third["rerip"] is False
    assert ".RERIP." not in third["release_name"]


def test_track_preparation_and_retry_keep_marker(client, environment):
    created = create(client, environment, rerip=True)
    ident = created["id"]
    gate(ident, "PREPARING_TRACKS")
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {
            **job.analysis,
            "tracks": [],
            "crop": dict.fromkeys(("top", "bottom", "left", "right"), 0),
        }
        db.add(TrackSelection(job_id=ident, audio_track_ids=[], subtitle_track_ids=[]))
        db.commit()
    task, job = run_stage(ident, "PREPARING_TRACKS")
    assert task.status == "SUCCEEDED", task.error_message
    assert job.rerip and job.release_name == created["release_name"]
    with session() as db:
        for queued in db.scalars(select(Task).where(Task.job_id == ident, Task.status == "QUEUED")):
            queued.status = "CANCELLED"
        task = db.get(Task, task.id)
        task.status = "FAILED"
        db.get(MovieJob, ident).state = "PREPARING_TRACKS"
        db.commit()
    response = client.post(f"/api/tasks/{task.id}/retry")
    assert response.status_code == 202, response.text
    from worker.tasks import execute

    execute.run(response.json()["id"])
    restored = client.get(f"/api/jobs/{ident}").json()
    assert restored["rerip"] is True and restored["release_name"] == created["release_name"]
