"""Validation acceptance, legacy revalidation and stale attempts using tiny native fixtures."""

import hashlib
import json
import shutil
import subprocess

import pytest
from sqlalchemy import select

from backend.app.services import enqueue
from shared.db import session
from shared.models import Artifact, EncodeConfig, MovieJob, Task
from tests.conftest import gate
from worker.adapters.media import video_metadata
from worker.runtime import TaskContext
from worker.tasks import execute

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires the native media test image")


@pytest.fixture
def candidate(new_job, environment):
    ident = new_job["id"]
    source = environment.source_root / "Movie.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=64x48:r=24:d=0.5",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(source),
        ],
        check=True,
    )
    metadata = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(source)]
        )
    )
    relative = "encode/revision/video.mkv"
    path = environment.workspace_root / ident / relative
    path.parent.mkdir(parents=True)
    shutil.copyfile(source, path)
    gate(ident, "VALIDATING_ENCODE")
    with session() as db:
        job = db.get(MovieJob, ident)
        job.source_size, job.source_mtime_ns = source.stat().st_size, str(source.stat().st_mtime_ns)
        job.analysis = {
            **job.analysis,
            "video": video_metadata(metadata),
            "crop": dict.fromkeys(("top", "bottom", "left", "right"), 0),
            "encoded_path": relative,
            "encode_revision": {"id": "current"},
            "prepared_tracks": [],
        }
        db.add(EncodeConfig(job_id=ident, data={"profile_snapshot": {"codec": "x264", "bit_depth": 8}}))
        db.commit()
    return ident, path


def run_stage(ident, stage):
    with session() as db:
        job = db.get(MovieJob, ident)
        job.state = stage
        task = enqueue(db, job)
        db.commit()
        task_id = task.id
    execute.run(task_id)
    with session() as db:
        return db.get(Task, task_id), db.get(MovieJob, ident)


@pytest.mark.parametrize("interruption", ["none", "cancel", "stale", "replace"])
@pytest.mark.parametrize("passes", [True, False])
def test_qc_verdict_belongs_to_accepted_attempt(candidate, passes, interruption, monkeypatch):
    ident, path = candidate
    with session() as db:
        if not passes:
            config = db.scalar(select(EncodeConfig).where(EncodeConfig.job_id == ident))
            config.data = {"profile_snapshot": {"codec": "x264", "bit_depth": 10}}
        db.commit()
    artifact = TaskContext.artifact

    def after_report(ctx, path_written, kind, **kwargs):
        relative = artifact(ctx, path_written, kind, **kwargs)
        if kind == "VALIDATION" and interruption == "replace":
            replacement = path.with_suffix(".new")
            replacement.write_bytes(path.read_bytes())
            replacement.replace(path)
        if kind == "VALIDATION" and interruption in {"cancel", "stale"}:
            with session() as db:
                task = db.get(Task, ctx.task_id)
                if interruption == "cancel":
                    task.cancel_requested = True
                else:
                    task.run_token, task.status = None, "FAILED"
                db.commit()
        return relative

    monkeypatch.setattr(TaskContext, "artifact", after_report)
    task, job = run_stage(ident, "VALIDATING_ENCODE")
    if interruption == "none":
        assert task.status == ("SUCCEEDED" if passes else "FAILED"), task.error_message
        assert job.validation["valid"] is passes
        assert job.validation["encoded_identity"]["revision"] == "current"
        assert job.validation["encoded_identity"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert not (passes and job.validation["errors"])
    else:
        assert task.status in ("CANCELLED", "FAILED")
        assert job.validation == {}
        assert job.state == "VALIDATING_ENCODE"
    with session() as db:
        assert db.scalar(
            select(Artifact.id).where(Artifact.task_id == task.id, Artifact.artifact_type == "VALIDATION")
        )


def test_legacy_mux_revalidates_retained_video_without_encoding(candidate, environment):
    ident, path = candidate
    with session() as db:
        db.get(MovieJob, ident).validation = {"valid": True, "metrics": {}}
        db.commit()
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "SUCCEEDED", task.error_message
    assert job.validation["encoded_identity"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert job.validation["metrics"]["encoded_frames"] == 12
    assert (environment.completed_root / job.analysis["final_path"]).is_file()
    assert all("HandBrakeCLI" not in cmd[0] for cmd in task.command_json)


def test_replacement_while_qc_reads_pinned_input_is_not_accepted(candidate, monkeypatch):
    from worker.pipeline import stages

    ident, path = candidate
    inspect = stages.inspect_encode

    def inspect_after_replace(ctx, steps, config, source, pinned, canonical):
        replacement = path.with_suffix(".new")
        replacement.write_bytes(b"not the video being validated")
        replacement.replace(path)
        assert pinned.read_bytes() != path.read_bytes()
        return inspect(ctx, steps, config, source, pinned, canonical)

    monkeypatch.setattr(stages, "inspect_encode", inspect_after_replace)
    task, job = run_stage(ident, "VALIDATING_ENCODE")
    assert task.status == "FAILED" and "changed" in task.error_message
    assert job.validation == {}
