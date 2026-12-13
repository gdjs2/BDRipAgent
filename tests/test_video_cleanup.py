import hashlib
from datetime import timedelta

import pytest
from sqlalchemy import select

from shared.db import session
from shared.models import Artifact, MovieJob, Task, now
from tests.test_job_cleanup import file
from worker.output_backups import cleanup_replaced_videos
from worker.pipeline.validation import file_stamp


@pytest.mark.parametrize(
    "status,verdict,expires",
    [
        ("RUNNING", "matched", False),
        ("FAILED", "matched", False),
        ("CANCELLED", "matched", False),
        ("SUCCEEDED", "legacy", False),
        ("SUCCEEDED", "wrong revision", False),
        ("SUCCEEDED", "failed qc", False),
        ("SUCCEEDED", "matched", True),
    ],
)
def test_encoded_video_expires_only_after_matching_qc(client, new_job, environment, status, verdict, expires):
    job_id = new_job["id"]
    old = file(environment.workspace_root / job_id / "encode/old/video.mkv", b"old video")
    new = file(environment.workspace_root / job_id / "encode/new/video.mkv", b"replacement")
    with session() as db:
        task = db.scalar(select(Task).where(Task.job_id == job_id))
        task.status = status
        job = db.get(MovieJob, job_id)
        job.analysis = {**job.analysis, "encoded_path": "encode/new/video.mkv"}
        identity = {
            "revision": "old" if verdict == "wrong revision" else None,
            "path": job.analysis["encoded_path"],
            "sha256": hashlib.sha256(new.read_bytes()).hexdigest(),
            "file_stamp": file_stamp(new.stat()),
        }
        job.validation = {"valid": verdict != "failed qc"}
        if verdict != "legacy":
            job.validation = {**job.validation, "encoded_identity": identity}
        for path in (old, new):
            db.add(
                Artifact(
                    job_id=job_id,
                    task_id=task.id,
                    artifact_type="ENCODED_VIDEO",
                    storage="workspace",
                    path=str(path.relative_to(environment.workspace_root / job_id)),
                    size=path.stat().st_size,
                )
            )
        db.commit()
    cleanup_replaced_videos()
    assert old.exists() == (not expires)
    assert new.read_bytes() == b"replacement"
    assert (environment.source_root / "Movie.mkv").exists()


def test_remux_removes_exported_video_links_while_next_stage_is_queued(client, new_job, environment):
    job_id = new_job["id"]
    old = file(environment.completed_root / job_id / "old/movie.mkv")
    new = file(environment.completed_root / job_id / "new/movie.mkv", b"new mux")
    encoded = file(environment.workspace_root / job_id / "encode/current/video.mkv", b"remux input")
    export = environment.artifacts_root / "20260101-000000 [ART] Movie-WiKi/Movie-WiKi/movie.mkv"
    export.parent.mkdir(parents=True)
    export.hardlink_to(old)
    staging = environment.completed_root / job_id / "releases/old/movie.mkv"
    staging.parent.mkdir(parents=True)
    staging.hardlink_to(old)
    with session() as db:
        task = db.scalar(select(Task).where(Task.job_id == job_id))
        task.status = "SUCCEEDED"
        older = Task(
            job_id=job_id,
            type="release",
            stage="RELEASING",
            status="SUCCEEDED",
            created_at=now() - timedelta(days=1),
        )
        db.add(older)
        db.flush()
        job = db.get(MovieJob, job_id)
        job.analysis = {
            **job.analysis,
            "final_path": str(new.relative_to(environment.completed_root)),
            "encoded_path": "encode/current/video.mkv",
        }
        db.add(Task(job_id=job_id, type="screenshots", stage="EXTRACTING_SCREENSHOTS", status="QUEUED"))
        for path, kind, storage in [
            (old, "FINAL_MKV", "completed"),
            (new, "FINAL_MKV", "completed"),
            (export, "RELEASE_MEDIA", "artifacts"),
        ]:
            root = environment.artifacts_root if storage == "artifacts" else environment.completed_root
            db.add(
                Artifact(
                    job_id=job_id,
                    task_id=task.id if path == new else older.id,
                    artifact_type=kind,
                    storage=storage,
                    path=str(path.relative_to(root)),
                    size=path.stat().st_size,
                    info={
                        "staging": {
                            "storage": "completed",
                            "path": str(staging.relative_to(environment.completed_root)),
                        }
                    }
                    if path == export
                    else {},
                )
            )
        db.commit()
    cleanup_replaced_videos()
    assert not old.exists() and not export.exists() and not staging.exists()
    assert new.read_bytes() == b"new mux" and encoded.read_bytes() == b"remux input"


def test_superseded_and_active_encodes_remain_until_a_replacement_is_validated(client, new_job, environment):
    from worker.output_backups import cleanup_expired_outputs, retire_outputs

    job_id = new_job["id"]
    root = environment.workspace_root / job_id
    old = file(root / "encode/first/video.mkv", b"validated first version")
    second = file(root / "encode/second/video.mkv", b"failed QC")
    newest = file(root / "encode/latest/video.mkv", b"retry")
    live = file(root / "encode/concurrent/video.mkv", b"running producer")
    with session() as db:
        finished = db.scalar(select(Task).where(Task.job_id == job_id))
        finished.status = "SUCCEEDED"
        other = Task(job_id=job_id, lane="other", stage="ENCODING", type="encode", status="RUNNING")
        db.add(other)
        db.flush()
        for path in (old, second, newest, live):
            db.add(
                Artifact(
                    job_id=job_id,
                    task_id=other.id if path == live else finished.id,
                    artifact_type="ENCODED_VIDEO",
                    storage="workspace",
                    path=str(path.relative_to(root)),
                    size=path.stat().st_size,
                )
            )
        db.flush()
        job = db.get(MovieJob, job_id)
        # A marker from a previous worker must not authorize cleanup after upgrade.
        retire_outputs(
            db,
            job,
            kinds={"ENCODED_VIDEO"},
            keep_paths={("workspace", str(p.relative_to(root))) for p in (second, newest, live)},
        )
        job.analysis = {"encoded_path": str(second.relative_to(root)), "encode_revision": {"id": "second"}}
        job.validation = {"valid": False}
        db.commit()
    cleanup_expired_outputs()
    assert old.is_file()
    with session() as db:
        job = db.get(MovieJob, job_id)
        job.analysis = {
            "encoded_path": str(newest.relative_to(root)),
            "encode_revision": {"id": "latest", "previous": {"encoded_path": str(second.relative_to(root))}},
        }
        job.validation = {}
        db.commit()
    cleanup_replaced_videos()
    assert all(path.is_file() for path in (old, second, newest, live))
    with session() as db:
        db.get(MovieJob, job_id).validation = {
            "valid": True,
            "encoded_identity": {
                "path": str(newest.relative_to(root)),
                "revision": "latest",
                "sha256": hashlib.sha256(newest.read_bytes()).hexdigest(),
                "file_stamp": file_stamp(newest.stat()),
            },
        }
        db.commit()
    cleanup_replaced_videos()
    assert not old.exists() and not second.exists()
    assert newest.read_bytes() == b"retry"
    assert live.read_bytes() == b"running producer"
