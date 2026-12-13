from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from backend.app import queue
from shared.config import get_settings
from shared.db import engine, session
from shared.models import MovieJob, SystemSettings, Task
from shared.profile_defaults import DEFAULT_PROFILES
from worker.pipeline.artifact_archives import ensure_archives


def complete(job_id):
    with session() as db:
        job = db.get(MovieJob, job_id)
        job.state = "COMPLETE"
        job.analysis = {
            **job.analysis,
            "release_result": {"bundle_path": "20261128-000000 [ART] Movie-WiKi", "artifacts": []},
        }
        for task in db.scalars(select(Task).where(Task.job_id == job_id)):
            task.status = "SUCCEEDED"
        db.commit()


def dispatch_archives():
    with session() as db:
        ensure_archives(db)
        db.commit()


def test_zip_generation_defaults_off_and_is_durable_opt_in(client, new_job):
    complete(new_job["id"])
    assert client.get("/api/system/settings").json() == {
        **{f"default_profile_{category}": name for category, name in DEFAULT_PROFILES.items()},
        "generate_artifact_archives": False,
        "default_rate_control": "crf",
        "encoding_bitrate_unit": "Mbps",
    }
    dispatch_archives()
    with session() as db:
        assert not db.scalar(select(Task).where(Task.type == "archive_artifacts"))
    enabled = client.patch("/api/system/settings", json={"generate_artifact_archives": True})
    assert enabled.status_code == 200 and enabled.json()["generate_artifact_archives"]
    with session() as db:
        assert db.get(SystemSettings, 1).generate_artifact_archives is True
    dispatch_archives()
    dispatch_archives()
    with session() as db:
        tasks = list(db.scalars(select(Task).where(Task.type == "archive_artifacts")))
        assert len(tasks) == 1 and tasks[0].status == "QUEUED"
        task_id = tasks[0].id
    disabled = client.patch("/api/system/settings", json={"generate_artifact_archives": False})
    assert disabled.json() == {
        **{f"default_profile_{category}": name for category, name in DEFAULT_PROFILES.items()},
        "generate_artifact_archives": False,
        "default_rate_control": "crf",
        "encoding_bitrate_unit": "Mbps",
    }
    with session() as db:
        assert db.get(Task, task_id).status == "CANCELLED"
        assert db.get(MovieJob, new_job["id"]).state == "COMPLETE"
        assert "artifact_archive_request" not in db.get(MovieJob, new_job["id"]).analysis
    assert client.post(f"/api/tasks/{task_id}/retry", json={}).status_code == 409
    dispatch_archives()
    client.patch("/api/system/settings", json={"generate_artifact_archives": True})
    dispatch_archives()
    with session() as db:
        tasks = list(db.scalars(select(Task).where(Task.type == "archive_artifacts")))
        assert sorted(t.status for t in tasks) == ["CANCELLED", "QUEUED"]


@pytest.mark.parametrize("status", ["QUEUED", "RUNNING"])
def test_disabled_generation_fences_stale_deliveries_and_cancels_optional_work(client, new_job, status):
    complete(new_job["id"])
    with session() as db:
        task = Task(
            job_id=new_job["id"],
            type="archive_artifacts",
            stage="ARCHIVING_ARTIFACTS",
            lane="artifacts",
            status=status,
        )
        db.add(task)
        db.flush()
        task_id = task.id
        job = db.get(MovieJob, new_job["id"])
        job.analysis = {
            **job.analysis,
            "artifact_archive_request": {
                "bundle_path": job.analysis["release_result"]["bundle_path"],
                "task_id": "original-attempt",
            },
        }
        assert task not in queue.available(db, queue.settings(db))
        db.commit()
    dispatch_archives()
    with session() as db:
        task = db.get(Task, task_id)
        assert task.status == ("CANCELLED" if status == "QUEUED" else "RUNNING")
        assert task.cancel_requested == (status == "RUNNING")
        assert "artifact_archive_request" not in db.get(MovieJob, new_job["id"]).analysis


def test_existing_archives_are_preserved_when_generation_is_disabled(client, new_job, environment):
    complete(new_job["id"])
    archive = environment.artifacts_root / "existing.zip"
    archive.write_bytes(b"keep this ZIP")
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.analysis = {
            "release_result": {
                "bundle_path": "existing",
                "artifacts": [{"kind": "RELEASE_ARCHIVE", "path": "existing.zip"}],
            }
        }
        db.commit()
    client.patch("/api/system/settings", json={"generate_artifact_archives": False})
    dispatch_archives()
    assert archive.read_bytes() == b"keep this ZIP"
    current = client.get(f"/api/jobs/{new_job['id']}").json()
    assert current["analysis"]["release_result"]["artifacts"][0]["kind"] == "RELEASE_ARCHIVE"


def test_system_settings_validate_values_and_require_authentication(client):
    for body in (
        {},
        {"generate_artifact_archives": "false"},
        {"generate_artifact_archives": True, "unknown": True},
        {"default_rate_control": "2.5"},
        {"encoding_bitrate_unit": "MB/s"},
        {"encoding_bitrate_unit": None},
    ):
        assert client.patch("/api/system/settings", json=body).status_code == 422
    client.headers.clear()
    assert client.get("/api/system/settings").status_code == 401
    assert client.patch("/api/system/settings", json={"generate_artifact_archives": True}).status_code == 401


def test_system_settings_migration_defaults_off_and_preserves_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/system-upgrade.sqlite")
    get_settings.cache_clear()
    engine.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0011")
        with engine().begin() as connection:
            connection.execute(sa.text("UPDATE queue_settings SET paused=true, max_other_tasks=5"))
        command.upgrade(config, "head")
        with engine().connect() as connection:
            assert not connection.scalar(sa.text("SELECT generate_artifact_archives FROM system_settings"))
            row = connection.execute(sa.text("SELECT * FROM queue_settings")).mappings().one()
            assert row["paused"] and row["max_other_tasks"] == 5
        command.check(config)
        with engine().begin() as connection:
            connection.execute(sa.text("UPDATE system_settings SET generate_artifact_archives=true"))
        command.downgrade(config, "0013")
        command.upgrade(config, "head")
        with engine().connect() as connection:
            assert connection.execute(
                sa.text(
                    "SELECT generate_artifact_archives, default_rate_control, encoding_bitrate_unit FROM system_settings"
                )
            ).one() == (True, "crf", "Mbps")
    finally:
        engine().dispose()
        engine.cache_clear()
        get_settings.cache_clear()


def test_new_jobs_snapshot_method_and_unit_patches_do_not_change_archive_jobs(client, environment, new_job):
    old_id = new_job["id"]
    assert new_job["analysis"]["default_rate_control"] == "crf"
    complete(old_id)
    assert client.patch("/api/system/settings", json={"generate_artifact_archives": True}).is_success
    dispatch_archives()
    assert client.patch("/api/system/settings", json={"default_rate_control": "bitrate"}).json() == {
        **{f"default_profile_{category}": name for category, name in DEFAULT_PROFILES.items()},
        "default_rate_control": "bitrate",
        "encoding_bitrate_unit": "Mbps",
        "generate_artifact_archives": True,
    }
    assert client.patch("/api/system/settings", json={"encoding_bitrate_unit": "Kbps"}).is_success
    with session() as db:
        assert db.scalar(select(Task).where(Task.type == "archive_artifacts")).status == "QUEUED"
    for name in ["pair.mkv", "uhd.mkv"]:
        (environment.source_root / name).write_bytes(b"fixture")
    pair = client.post(
        "/api/jobs/pair",
        json={
            "source_path": "pair.mkv",
            "title": "Pair",
            "year": 2026,
            "analysis_profile": "x265-live",
            "second_profile": "x264-live",
        },
    )
    assert pair.status_code == 201, pair.text
    uhd = client.post(
        "/api/jobs",
        json={"source_path": "uhd.mkv", "title": "UHD", "analysis_profile": "x265-uhd", "year": 2026},
    )
    assert uhd.status_code == 201, uhd.text
    assert client.patch("/api/system/settings", json={"default_rate_control": "crf"}).is_success
    assert client.get("/api/system/settings").json()["encoding_bitrate_unit"] == "Kbps"
    assert client.get(f"/api/jobs/{old_id}").json()["analysis"]["default_rate_control"] == "crf"
    for job in [*pair.json(), uhd.json()]:
        loaded = client.get(f"/api/jobs/{job['id']}").json()
        assert loaded["analysis"]["default_rate_control"] == "bitrate"
        assert loaded["encode_config"] is None
        assert not any(t["type"] == "encode" for t in loaded["tasks"])
