import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Event as ThreadEvent

import pytest
import yaml
from sqlalchemy import select

from backend.app.job_title import TITLE_EDIT_STAGES, reconcile_pending_titles
from backend.app.schemas import ReleaseDetails
from backend.app.track_choices import source_key
from shared.db import session
from shared.models import (
    Artifact,
    Event,
    MovieJob,
    QueueSettings,
    Screenshot,
    SourceReleaseDetails,
    SourceTrackChoices,
    Task,
    TrackSelection,
    now,
)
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
    assert before["title_selection"]["available"] and before["title_selection"]["reason"] is None
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["title"] == "Alternate Movie"
    assert updated["release_name"] == "Alternate.Movie.2026.1080p.BluRay.x265.10bit-WiKi"
    assert updated["state"] == stage
    assert updated["tasks"] == before["tasks"]
    assert {key: value for key, value in updated["analysis"].items() if key != "title_change"} == before[
        "analysis"
    ]
    assert updated["analysis"]["title_change"]["phase"] == "applied"
    assert updated["imdb_metadata"] == before["imdb_metadata"]
    manifest = yaml.safe_load((environment.workspace_root / imdb_job["id"] / "manifest.yaml").read_text())
    assert manifest["job"]["title"] == updated["title"]
    assert manifest["job"]["release_name"] == updated["release_name"]
    with session() as db:
        event = db.scalar(
            select(Event)
            .where(Event.job_id == imdb_job["id"], Event.type == "title_updated")
            .order_by(Event.id.desc())
        )
        assert event.data["title"] == "Alternate Movie" and event.data["phase"] == "applied"
        assert event.data["release_name"] == updated["release_name"]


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
def test_late_title_request_reports_missing_inputs_without_touching_old_outputs(client, imdb_job, stage):
    gate(imdb_job["id"], stage)
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert before["title_selection"]["available"]
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    updated = response.json()
    assert updated["title"] == "Alternate Movie"
    assert updated["title_selection"]["error"]
    assert updated["tasks"] == before["tasks"] and updated["state"] == stage
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        assert job.title == "Movie" and job.release_name == before["release_name"]


@pytest.mark.parametrize("existing_output", ["final_path", "remux_revision", "artifact"])
def test_reencode_keeps_title_intent_pending_until_new_video_is_ready(client, imdb_job, existing_output):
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
    assert response.status_code == 200
    assert response.json()["title_selection"]["pending"]
    with session() as db:
        assert db.get(MovieJob, imdb_job["id"]).title == "Movie"


@pytest.mark.parametrize("task_type", ["prepare_tracks", "mux", "generate_release"])
def test_legacy_running_final_work_keeps_its_snapshot_until_completion(client, imdb_job, task_type):
    gate(imdb_job["id"], "ENCODING")
    with session() as db:
        db.add(Task(job_id=imdb_job["id"], type=task_type, stage="ENCODING", status="RUNNING"))
        db.commit()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    assert response.json()["title_selection"]["pending"]
    with session() as db:
        assert db.get(MovieJob, imdb_job["id"]).title == "Movie"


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


def sibling(client, original):
    response = client.post(
        "/api/jobs",
        json={"source_path": "Movie.mkv", "title": "Movie", "year": 2026, "analysis_profile": "x264-live"},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    with session() as db:
        anchor, peer = db.get(MovieJob, original["id"]), db.get(MovieJob, result["id"])
        peer.imdb_id, peer.imdb_metadata = anchor.imdb_id, copy.deepcopy(anchor.imdb_metadata)
        db.commit()
    return result


DETAILS = {"source": "Fixture Blu-ray", "chinese_name": "测试", "tracker": "https://example.com/announce"}


def retained(job_id, environment, *, state="COMPLETE", release=True):
    gate(job_id, state)
    workspace = environment.workspace_root / job_id
    (workspace / "encoded.mkv").write_bytes(b"retained encoded video")
    final = environment.completed_root / job_id / "old.mkv"
    final.parent.mkdir(exist_ok=True)
    final.write_bytes(b"previous completed mux")
    with session() as db:
        job = db.get(MovieJob, job_id)
        job.validation = {"valid": True}
        job.analysis = {
            **job.analysis,
            "encoded_path": "encoded.mkv",
            "final_path": str(final.relative_to(environment.completed_root)),
            "prepared_tracks": [],
            "screenshot_selection": {"count": 1, "candidate_ids": [1]},
            **({"release_details": DETAILS, "release_result": {"details": DETAILS}} if release else {}),
        }
        db.add(TrackSelection(job_id=job_id, audio_track_ids=[], subtitle_track_ids=[]))
        db.add(Screenshot(job_id=job_id, candidate_id=1, selected=True, info={"source_frame_number": 7}))
        db.commit()


def reconcile_titles():
    with session() as db:
        changed = reconcile_pending_titles(db)
        result = [job.id for job in changed]
        db.commit()
        return result


def test_title_choice_changes_all_source_variants_and_preserves_codecs(client, imdb_job):
    peer = sibling(client, imdb_job)
    gate(imdb_job["id"], "ENCODING")
    gate(peer["id"], "RUNNING_CRF_ANALYSIS")
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    first, second = response.json(), client.get(f"/api/jobs/{peer['id']}").json()
    assert first["title"] == second["title"] == "Alternate Movie"
    assert "x265.10bit" in first["release_name"] and "x264-WiKi" in second["release_name"]
    assert first["analysis"]["title_change"]["id"] == second["analysis"]["title_change"]["id"]
    assert first["title_selection"]["variant_count"] == 2


def test_same_title_applies_to_divergent_peer_and_recovers_old_api_drift(client, imdb_job):
    peer = sibling(client, imdb_job)
    with session() as db:
        db.get(MovieJob, peer["id"]).title = "Other spelling"
        db.commit()
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert before["title_selection"]["needs_sync"]
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Movie"})
    assert response.status_code == 200 and not response.json()["title_selection"]["needs_sync"]
    with session() as db:
        assert db.get(MovieJob, peer["id"]).title == "Movie"
        db.get(MovieJob, peer["id"]).title = "Old API changed it again"
        db.commit()
    assert peer["id"] in reconcile_titles()
    with session() as db:
        assert db.get(MovieJob, peer["id"]).title == "Movie"


def test_running_release_finishes_unchanged_before_all_variants_regenerate(client, environment, imdb_job):
    peer = sibling(client, imdb_job)
    retained(peer["id"], environment, state="GENERATING_RELEASE")
    with session() as db:
        task = Task(
            job_id=peer["id"],
            type="generate_release",
            stage="GENERATING_RELEASE",
            status="RUNNING",
            run_token="old-release-lease",
            worker_id="unchanged-worker",
            progress=34,
            command_json=[["python", "release_runner.py", "old-request.json"]],
        )
        db.add(task)
        db.commit()
        running_id = task.id
    before = client.get(f"/api/jobs/{peer['id']}").json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200 and response.json()["title_selection"]["pending"]
    after = client.get(f"/api/jobs/{peer['id']}").json()
    assert after["title"] == "Alternate Movie" and after["release_name"] == before["release_name"]
    assert after["tasks"] == before["tasks"]
    assert {key: value for key, value in after["analysis"].items() if key != "title_change"} == before[
        "analysis"
    ]
    assert reconcile_titles() == []
    with session() as db:
        job = db.get(MovieJob, peer["id"])
        assert job.title == "Movie" and job.analysis["release_result"] == {"details": DETAILS}
        task = db.get(Task, running_id)
        task.status, task.finished_at = "SUCCEEDED", now()
        job.state = "COMPLETE"
        db.commit()
    assert peer["id"] in reconcile_titles()
    updated = client.get(f"/api/jobs/{peer['id']}").json()
    assert (
        updated["state"] == "PREPARING_TRACKS" and updated["analysis"]["title_change"]["phase"] == "applying"
    )
    assert updated["analysis"]["remux_revision"]["reuse_screenshots"]
    assert updated["analysis"]["remux_revision"]["previous"]["release_name"] == before["release_name"]
    assert updated["analysis"]["title_change"]["requires_release"]
    assert (
        next(task for task in updated["tasks"] if task["id"] == running_id)["run_token"]
        == "old-release-lease"
    )
    assert not any(task["type"] == "encode" for task in updated["tasks"])


def test_queued_first_release_is_replaced_and_remains_authorized(client, environment, imdb_job):
    retained(imdb_job["id"], environment, state="GENERATING_RELEASE", release=False)
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        details = ReleaseDetails.model_validate(DETAILS).model_dump()
        job.analysis = {**job.analysis, "release_details": details}
        db.add(
            SourceReleaseDetails(
                source_key=source_key(job),
                revision=1,
                data={
                    "source_job_id": job.id,
                    "title": job.title,
                    "details": details,
                    "approved_revision": 1,
                    "approved_by_job_id": job.id,
                },
            )
        )
        old = Task(job_id=job.id, type="generate_release", stage=job.state, status="QUEUED", held=True)
        db.add(old)
        db.commit()
        old_id = old.id
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    changed = response.json()
    previous = next(task for task in changed["tasks"] if task["id"] == old_id)
    assert previous["status"] == "CANCELLED" and previous["cancel_requested"] and previous["held"]
    assert changed["analysis"]["title_change"]["requires_release"]
    assert changed["analysis"]["title_change"]["release_details_approved"]
    assert not changed["analysis"]["title_change"]["awaiting_release_confirmation"]
    assert [task["type"] for task in changed["tasks"] if task["status"] == "QUEUED"] == ["prepare_tracks"]


def test_missing_retained_input_reports_shared_error_and_explicit_retry(client, environment, imdb_job):
    peer = sibling(client, imdb_job)
    retained(peer["id"], environment)
    (environment.workspace_root / peer["id"] / "encoded.mkv").unlink()
    before = client.get(f"/api/jobs/{peer['id']}").json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200 and response.json()["title_selection"]["error"]
    first_request = response.json()["analysis"]["title_change"]["id"]
    failed = client.get(f"/api/jobs/{peer['id']}").json()
    assert failed["tasks"] == before["tasks"] and failed["release_name"] == before["release_name"]
    assert reconcile_titles() == [] and reconcile_titles() == []
    (environment.workspace_root / peer["id"] / "encoded.mkv").write_bytes(b"restored encoded video")
    retried = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert retried.status_code == 200 and not retried.json()["title_selection"]["error"]
    assert retried.json()["analysis"]["title_change"]["id"] != first_request
    assert client.get(f"/api/jobs/{peer['id']}").json()["state"] == "PREPARING_TRACKS"


def test_latest_pending_title_coalesces_and_recovers_detached_snapshot(client, environment, imdb_job):
    retained(imdb_job["id"], environment, state="GENERATING_RELEASE")
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        metadata = copy.deepcopy(job.imdb_metadata)
        metadata["title_options"].append({"title": "Third Movie"})
        job.imdb_metadata = metadata
        task = Task(job_id=job.id, type="generate_release", stage=job.state, status="RUNNING")
        db.add(task)
        db.commit()
        task_id = task.id
    first = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"}).json()
    latest = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Third Movie"}).json()
    assert first["analysis"]["title_change"]["id"] != latest["analysis"]["title_change"]["id"]
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        job.analysis = {**job.analysis, "title_change": first["analysis"]["title_change"]}
        task = db.get(Task, task_id)
        task.status, task.finished_at = "SUCCEEDED", now()
        job.state = "COMPLETE"
        db.commit()
    reconcile_titles()
    result = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert (
        result["title"] == "Third Movie"
        and result["analysis"]["title_change"]["id"] == latest["analysis"]["title_change"]["id"]
    )
    assert len([task for task in result["tasks"] if task["type"] == "prepare_tracks"]) == 1


def test_failed_regeneration_does_not_retry_automatically(client, environment, imdb_job):
    retained(imdb_job["id"], environment)
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"}).json()
    task_id = response["analysis"]["title_change"]["first_task_id"]
    with session() as db:
        task = db.get(Task, task_id)
        task.status, task.error_message = "FAILED", "Fixture disk failure"
        db.commit()
    reconcile_titles()
    failure = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert failure["title_selection"]["error"] == "Fixture disk failure"
    assert reconcile_titles() == []
    assert client.get(f"/api/jobs/{imdb_job['id']}").json()["tasks"] == failure["tasks"]


def test_deleted_donor_new_variants_and_old_api_created_variants_inherit(client, imdb_job):
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    with session() as db:
        original = db.get(MovieJob, imdb_job["id"])
        original.deleted_at = now()
        db.commit()
    inherited = sibling(client, imdb_job)
    assert inherited["title"] == "Alternate Movie"  # New API initialization hook.
    with session() as db:
        template = db.get(MovieJob, inherited["id"])
        old_api = MovieJob(
            source_path=template.source_path,
            source_size=template.source_size,
            source_mtime_ns=template.source_mtime_ns,
            title="Old API title",
            year=template.year,
            release_name="Old.API.title.2026.1080p.BluRay.x265.10bit-WiKi",
            analysis_profile="x265-live",
            analysis={},
            screenshot_policy=template.screenshot_policy,
        )
        db.add(old_api)
        db.commit()
        old_api_id = old_api.id
    assert old_api_id in reconcile_titles()
    with session() as db:
        assert db.get(MovieJob, old_api_id).title == "Alternate Movie"


def test_unrelated_source_identities_and_removed_variants_are_untouched(client, environment, imdb_job):
    peer = sibling(client, imdb_job)
    with session() as db:
        db.get(MovieJob, peer["id"]).source_mtime_ns = "different-source-version"
        db.commit()
    (environment.source_root / "Other.mkv").write_bytes(b"other source")
    other = client.post("/api/jobs", json={"source_path": "Other.mkv", "title": "Other", "year": 2025}).json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200 and response.json()["title_selection"]["variant_count"] == 1
    assert client.get(f"/api/jobs/{peer['id']}").json()["title"] == "Movie"
    assert client.get(f"/api/jobs/{other['id']}").json()["title"] == "Other"


def test_unused_maintenance_does_not_create_queue_settings(environment):
    with session() as db:
        assert reconcile_pending_titles(db) == []
        assert not db.get(QueueSettings, 1)


def test_previous_release_requires_retained_selected_frames_before_regeneration(
    client, environment, imdb_job
):
    retained(imdb_job["id"], environment)
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        job.analysis = {key: value for key, value in job.analysis.items() if key != "screenshot_selection"}
        db.delete(db.scalar(select(Screenshot).where(Screenshot.job_id == job.id)))
        db.commit()
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    assert "selected screenshot frames" in response.json()["title_selection"]["error"]
    assert response.json()["tasks"] == before["tasks"]
    with session() as db:
        assert db.get(MovieJob, imdb_job["id"]).title == "Movie"


def test_final_mux_without_previous_release_does_not_approve_release_details(client, environment, imdb_job):
    retained(imdb_job["id"], environment, state="WAITING_FOR_RELEASE_DETAILS", release=False)
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200
    assert not response.json()["analysis"]["title_change"]["requires_release"]
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        for task in db.scalars(select(Task).where(Task.job_id == job.id)):
            task.status = "SUCCEEDED"
        job.state = "WAITING_FOR_RELEASE_DETAILS"
        db.commit()
    reconcile_titles()
    result = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert result["analysis"]["title_change"]["phase"] == "applied"
    assert result["state"] == "WAITING_FOR_RELEASE_DETAILS"
    assert not any(task["type"] == "generate_release" for task in result["tasks"])


def test_reencode_title_regeneration_waits_for_unconfirmed_track_discovery(client, environment, imdb_job):
    retained(imdb_job["id"], environment, state="WAITING_FOR_TRACK_SELECTION")
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        db.add(
            SourceTrackChoices(
                source_key=source_key(job),
                revision=1,
                data={"discovery_version": 2, "confirmed_discovery_version": 1},
            )
        )
        db.commit()
    before = client.get(f"/api/jobs/{imdb_job['id']}").json()
    response = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert response.status_code == 200 and response.json()["title_selection"]["pending"]
    assert response.json()["tasks"] == before["tasks"]
    assert reconcile_titles() == []
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        assert job.title == "Movie" and job.state == "WAITING_FOR_TRACK_SELECTION"
        choices = db.get(SourceTrackChoices, source_key(job))
        choices.data = {**choices.data, "confirmed_discovery_version": 2}
        db.commit()
    assert imdb_job["id"] in reconcile_titles()
    with session() as db:
        job = db.get(MovieJob, imdb_job["id"])
        assert job.title == "Alternate Movie" and job.state == "PREPARING_TRACKS"


def test_failed_first_release_and_new_draft_require_explicit_approval_after_title_change(
    client, environment, imdb_job, monkeypatch
):
    from worker.pipeline.stages import HANDLERS, update_analysis
    from worker.tasks import execute

    retained(imdb_job["id"], environment, state="WAITING_FOR_RELEASE_DETAILS", release=False)
    workspace = environment.workspace_root / imdb_job["id"]
    for name in ["before.src.png", "before.encode.png"]:
        (workspace / name).write_bytes(b"retained comparison fixture")
    with session() as db:
        shot = db.scalar(select(Screenshot).where(Screenshot.job_id == imdb_job["id"]))
        shot.info = {
            **shot.info,
            "source_total_frames": 100,
            "source_pts_seconds": 1,
            "b_frames_verified": True,
            "picture_type": "B",
            "encoded_picture_type": "B",
            "comparisons": {"src": "before.src.png", "encode": "before.encode.png"},
        }
        db.commit()
    url = f"/api/jobs/{imdb_job['id']}/release"
    approved = client.post(url, json=DETAILS)
    assert approved.status_code == 202, approved.text
    old_release = next(task for task in approved.json()["tasks"] if task["status"] == "QUEUED")

    def failed_release(ctx):
        raise RuntimeError("Expected initial release failure")

    monkeypatch.setitem(HANDLERS, "generate_release", failed_release)
    execute(old_release["id"])
    draft = {**DETAILS, "chinese_name": "Unapproved draft B"}
    saved = client.patch(url, json=draft)
    assert saved.status_code == 200, saved.text
    assert not saved.json()["analysis"]["shared_release_details"]["approved"]
    renamed = client.patch(f"/api/jobs/{imdb_job['id']}/title", json={"title": "Alternate Movie"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["analysis"]["title_change"]["awaiting_release_confirmation"]
    assert "release_details" not in renamed.json()["analysis"]["title_change"]
    for kind in ["prepare_tracks", "mux", "render_screenshots"]:
        monkeypatch.setitem(HANDLERS, kind, lambda ctx: None)
        job = client.get(f"/api/jobs/{imdb_job['id']}").json()
        queued = next(task for task in job["tasks"] if task["status"] == "QUEUED")
        assert queued["type"] == kind
        execute(queued["id"])
    assert reconcile_titles() == []
    waiting = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert waiting["state"] == "WAITING_FOR_RELEASE_DETAILS"
    assert waiting["title_selection"]["awaiting_release_confirmation"]
    assert not any(
        task["type"] == "generate_release" and task["status"] == "QUEUED" for task in waiting["tasks"]
    )
    explicitly_approved = client.post(url, json=draft)
    assert explicitly_approved.status_code == 202, explicitly_approved.text
    monkeypatch.setitem(
        HANDLERS, "generate_release", lambda ctx: update_analysis({"release_result": {"details": draft}})
    )
    new_release = next(task for task in explicitly_approved.json()["tasks"] if task["status"] == "QUEUED")
    execute(new_release["id"])
    reconcile_titles()
    complete = client.get(f"/api/jobs/{imdb_job['id']}").json()
    assert complete["state"] == "COMPLETE" and complete["analysis"]["title_change"]["phase"] == "applied"
    assert not complete["title_selection"]["awaiting_release_confirmation"]
