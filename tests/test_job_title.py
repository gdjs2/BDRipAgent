import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Event as ThreadEvent

import pytest
import yaml
from sqlalchemy import select

from backend.app.job_title import TITLE_EDIT_STAGES
from shared.db import session
from shared.models import Artifact, Event, MovieJob, Task, now
from tests.conftest import gate


@pytest.fixture
def imdb_job(new_job):
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.imdb_id = "tt0133093"
        job.imdb_metadata = {
            "imdb_id": job.imdb_id,
            "title": "Movie",
            "year": job.year,
            "title_options": [{"title": "Movie"}, {"title": "Alternate Movie"}],
        }
        db.commit()
    return new_job


@pytest.mark.parametrize("stage", sorted(TITLE_EDIT_STAGES))
def test_saved_imdb_title_can_change_before_track_preparation(client, environment, imdb_job, stage):
    gate(imdb_job["id"], stage)
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert before["title_selection"] == {"available": True, "reason": None}
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["title"] == "Alternate Movie"
    assert updated["release_name"] == "Alternate.Movie.2026.1080p.BluRay.x265.10bit-WiKi"
    assert updated["state"] == stage
    assert updated["tasks"] == before["tasks"]
    assert updated["analysis"] == before["analysis"]
    assert updated["imdb_metadata"] == before["imdb_metadata"]
    manifest = yaml.safe_load((environment.workspace_root / imdb_job["id"] / "manifest.yaml").read_text())
    assert manifest["job"]["title"] == updated["title"]
    assert manifest["job"]["release_name"] == updated["release_name"]
    with session() as db:
        event = db.scalar(select(Event).where(Event.job_id == imdb_job["id"], Event.type == "title_updated"))
        assert event.data == {
            "previous_title": "Movie",
            "title": "Alternate Movie",
            "release_name": updated["release_name"],
        }


@pytest.mark.parametrize("paused", [False, True])
def test_edit_keeps_running_encode_lease_commands_and_pause_flags(client, imdb_job, paused):
    gate(imdb_job["id"], "ENCODING")
    with session() as db:
        task = Task(
            job_id=imdb_job["id"],
            type="encode",
            stage="ENCODING",
            status="RUNNING",
            run_token="running-encode-lease",
            worker_id="existing-worker",
            progress=38.5,
            progress_detail={"pid": 1234, "phase": "Encoding video"},
            command_json=[["HandBrakeCLI", "-i", "Movie.mkv", "-o", "encoded/video.mkv"]],
            can_pause=True,
            pause_requested=paused,
            paused_at=now() if paused else None,
            heartbeat_at=now(),
            started_at=now(),
            queue_priority=23,
        )
        db.add(task)
        db.commit()
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["tasks"] == before["tasks"]
    assert updated["state"] == "ENCODING"
    assert updated["encode_config"] == before["encode_config"]
    assert updated["validation"] == before["validation"]


def test_running_worker_finishes_with_new_title_and_same_encode_task(client, imdb_job, monkeypatch):
    from backend.app.services import enqueue
    from worker.pipeline.stages import HANDLERS, update_analysis
    from worker.tasks import execute

    gate(imdb_job["id"], "ENCODING")
    with session() as db:
        task = enqueue(db, db.get(MovieJob, imdb_job["id"]))
        db.commit()
        task_id = task.id
    started, finish = ThreadEvent(), ThreadEvent()

    def encode(ctx):
        assert ctx.job.title == "Movie"  # Worker already holds its original snapshot.
        started.set()
        assert finish.wait(10)
        ctx.check()
        return update_analysis({"encoded_path": "encoded/video.mkv"})

    monkeypatch.setitem(HANDLERS, "encode", encode)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(execute, task_id)
        try:
            assert started.wait(10)
            response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
            assert response.status_code == 200, response.text
            running = next(task for task in response.json()["tasks"] if task["id"] == task_id)
            assert running["status"] == "RUNNING" and not running["cancel_requested"]
        finally:
            finish.set()
        future.result(timeout=10)
    result = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert result["title"] == "Alternate Movie" and result["state"] == "VALIDATING_ENCODE"
    assert result["analysis"]["encoded_path"] == "encoded/video.mkv"
    assert next(task for task in result["tasks"] if task["id"] == task_id)["status"] == "SUCCEEDED"
    assert len([task for task in result["tasks"] if task["type"] == "encode"]) == 1


@pytest.mark.parametrize(
    "stage",
    [
        "PREPARING_TRACKS",
        "REMUXING",
        "SCREENSHOT_CANDIDATE_GENERATION",
        "WAITING_FOR_SCREENSHOT_SELECTION",
        "WAITING_FOR_RELEASE_DETAILS",
        "GENERATING_RELEASE",
        "COMPLETE",
    ],
)
def test_title_locks_before_naming_or_writing_final_mux(client, imdb_job, stage):
    gate(imdb_job["id"], stage)
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert not before["title_selection"]["available"]
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 409
    assert client.get(f"/api/jobs/{imdb_job['id']}").json() == before


@pytest.mark.parametrize("existing_output", ["final_path", "remux_revision", "artifact"])
def test_reencode_does_not_unlock_title_of_previous_output(client, imdb_job, existing_output):
    gate(imdb_job["id"], "ENCODING")
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        if existing_output == "artifact":
            task = db.scalar(select(Task).where(Task.job_id == job.id))
            db.add(
                Artifact(
                    job_id=job.id,
                    task_id=task.id,
                    artifact_type="FINAL_MKV",
                    storage="completed",
                    path="old-title.mkv",
                    size=1,
                )
            )
        else:
            job.analysis = {**job.analysis, existing_output: "existing-output"}
        db.commit()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 409
    assert client.get(f"/api/jobs/{imdb_job['id']}").json()["title"] == "Movie"


@pytest.mark.parametrize("task_type", ["prepare_tracks", "mux", "generate_release"])
def test_inconsistent_legacy_stage_cannot_rename_active_final_work(client, imdb_job, task_type):
    gate(imdb_job["id"], "ENCODING")
    with session() as db:
        db.add(Task(job_id=imdb_job["id"], type=task_type, stage="ENCODING", status="RUNNING"))
        db.commit()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 409


@pytest.mark.parametrize(
    "metadata",
    [None, {}, {"title_options": [{"title": "Movie"}]}],
)
def test_manual_or_single_title_jobs_cannot_change_title(client, new_job, metadata):
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.imdb_metadata = metadata
        db.commit()
    response = client.patch(f"/api/jobs/{new_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 409


def test_single_option_linked_job_is_not_editable(client, imdb_job):
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        metadata = copy.deepcopy(job.imdb_metadata)
        metadata["title_options"] = metadata["title_options"][:1]
        job.imdb_metadata = metadata
        db.commit()
    assert not client.get(f"/api/jobs/{imdb_job['id']}").json()["title_selection"]["available"]
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 409


@pytest.mark.parametrize("title", ["Another movie", "movie", "../outside"])
def test_only_exact_saved_options_are_accepted(client, imdb_job, title):
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": title})
    assert response.status_code == 409
    assert client.get(f"/api/jobs/{imdb_job['id']}").json()["title"] == "Movie"


@pytest.mark.parametrize(
    "body", [{}, {"title": ""}, {"title": "\nMovie"}, {"title": 42}, {"title": "Movie", "year": 2000}]
)
def test_invalid_title_requests_are_rejected(client, imdb_job, body):
    assert client.patch(f"/api/jobs/{imdb_job['id']}/title", json=body).status_code == 422


def test_title_updates_are_authenticated_and_idempotent(client, imdb_job):
    url = f"/api/jobs/{imdb_job['id']}/title"
    assert client.patch(url, json={"title": "Movie"}).status_code == 200
    with session() as db:
        assert not db.scalar(
            select(Event).where(Event.job_id == imdb_job["id"], Event.type == "title_updated")
        )
    client.headers.clear()
    assert client.patch(url, json={"title": "Alternate Movie"}).status_code == 401


def test_uhd_hdr_smoke_name_uses_current_workflow_and_prepared_audio(client, imdb_job):
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        job.analysis_profile = "x265-uhd"
        job.analysis = {
            **job.analysis,
            "workflow": "uhd",
            "hdr_label": "DV.HDR",
            "smoke_test": True,
            "prepared_tracks": [{"kind": "audio", "codec": "FLAC", "channels": 2}],
        }
        db.commit()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200, response.text
    assert response.json()["release_name"] == (
        "SMOKE-TEST.Alternate.Movie.2026.2160p.BluRay.x265.10bit.DV.HDR.FLAC.2.0-WiKi"
    )
