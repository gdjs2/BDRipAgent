import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app import queue
from shared.db import session
from shared.models import MovieJob, Task
from tests.conftest import gate
from tests.test_reencode import finished_encode, queued_encode  # noqa: F401
from tests.test_remux import completed_job as remux_fixture
from worker.adapters.handbrake import Crop
from worker.adapters.video_quality import (
    comparison_options,
    measure,
    progress_parser,
    quality_command,
    read_scores,
)

completed_job = remux_fixture


@pytest.fixture
def metric_binary():
    path = Path(os.environ.get("QUALITY_FFMPEG_BIN", "/opt/quality/bin/ffmpeg"))
    if not path.exists():
        pytest.skip("Build worker quality-tools to run real VMAF/XPSNR integration tests")
    return str(path)


@pytest.mark.parametrize("codec,depth", [("libx264", 8), ("libx265", 10), ("ffv1", 10)])
def test_real_metrics_crop_match_frames_and_measure_both_codecs(tmp_path, metric_binary, codec, depth):
    source = tmp_path / "source with ' brackets [x].mkv"
    encoded = tmp_path / "encoded.mkv"

    def run(args):
        return subprocess.run(args, check=True, capture_output=True, text=True)

    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x192:rate=24",
            "-frames:v",
            "48",
            "-c:v",
            "ffv1",
            str(source),
        ]
    )
    args = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(source),
        "-vf",
        "crop=320:160:0:16",
        "-pix_fmt",
        "yuv420p10le" if depth == 10 else "yuv420p",
        "-c:v",
        codec,
    ]
    if codec != "ffv1":
        args += ["-crf", "35", "-preset", "ultrafast"]
    if codec == "libx265":
        args += ["-x265-params", "pools=1:frame-threads=1"]
    run([*args, str(encoded)])
    src = {"width": 320, "height": 192, "bit_depth": 8, "fps": "24/1", "pix_fmt": "yuv420p"}
    enc = {**src, "height": 160, "bit_depth": depth, "pix_fmt": "yuv420p10le" if depth == 10 else "yuv420p"}
    updates, artifacts = [], []
    job = SimpleNamespace(
        state="COMPLETE",
        validation={"valid": True, "metrics": {"source_frames": 48, "encoded_frames": 48}},
        analysis={
            "encoded_path": "encoded.mkv",
            "video": src,
            "encoded_video": enc,
            "crop": {"top": 16, "bottom": 16, "left": 0, "right": 0},
        },
    )

    def output(category, name):
        path = tmp_path / category / "test" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def execute(command, **kwargs):
        proc = subprocess.run([str(x) for x in command], capture_output=True, text=True, cwd=tmp_path)
        assert proc.returncode == 0, proc.stderr
        return proc.stdout + proc.stderr

    ctx = SimpleNamespace(
        job=job,
        workspace=tmp_path,
        source=lambda: source,
        output=output,
        settings=SimpleNamespace(quality_ffmpeg_bin=metric_binary, quality_threads=2),
        run=execute,
        progress=lambda *a, **k: updates.append(k),
        artifact=lambda p, k: artifacts.append((p, k)),
    )
    measure(ctx)(None, job)
    scores = job.analysis["video_quality"]
    assert scores["frames"] == 48 and scores["scope"] == "full_video"
    assert scores["width"] == 320 and scores["height"] == 160
    assert scores["vmaf"]["mean"] > 30
    assert scores["vmaf"]["minimum"] <= scores["vmaf"]["p5"] <= 100
    assert scores["vmaf"]["minimum"] <= scores["vmaf"]["mean"] <= 100
    if codec == "ffv1":
        assert scores["xpsnr"]["minimum"] == "inf"
        assert scores["vmaf"]["mean"] > 99
    else:
        assert 10 < scores["xpsnr"]["minimum"] < 60
        assert scores["vmaf"]["mean"] < 99
    assert len(artifacts) == 3 and all(path.exists() for path, _ in artifacts)
    # Refuse a partial movie or a partial aggregate instead of displaying misleading scores.
    with pytest.raises(ValueError, match="every validated frame"):
        read_scores(tmp_path / "quality/test/vmaf.json", tmp_path / "quality/test/xpsnr.log", 49)


def test_progress_retains_partial_lines():
    parse = progress_parser(100)
    assert parse("fra") is None
    assert parse("me=25\nprogress=continue\n")["percentage"] == 25
    assert parse("frame=100\n")["indeterminate"] is True


def test_comparison_uses_reference_order_and_rejects_wrong_geometry():
    src = {"width": 1920, "height": 1080, "fps": "24000/1001", "bit_depth": 8, "pix_fmt": "yuv420p"}
    enc = {**src, "height": 800, "bit_depth": 10, "pix_fmt": "yuv420p10le"}
    crop = Crop(top=140, bottom=140, left=0, right=0)
    opts = comparison_options(src, enc, crop)
    command = quality_command("ffmpeg", "src", "dist", crop, opts, Path("quality/test"), 2)
    graph = command[command.index("-filter_complex") + 1]
    assert "[distv][refv]libvmaf" in graph and "[refx][distx]xpsnr" in graph
    assert "settb=expr=1001/24000,setpts=N" in graph
    assert opts["pixel_format"] == "yuv420p10le"
    with pytest.raises(ValueError, match="dimensions"):
        comparison_options(src, src, crop)
    with pytest.raises(ValueError, match="4:2:0"):
        comparison_options({**src, "pix_fmt": "yuv444p"}, enc, crop)


def test_quality_queue_is_independent_retryable_and_idempotent(client, finished_encode):  # noqa: F811
    job, _, _ = finished_encode
    url = f"/api/jobs/{job['id']}/quality"
    first = client.post(url, json={})
    assert first.status_code == 202, first.text
    task = first.json()
    assert task["lane"] == "quality" and task["type"] == "measure_quality"
    assert client.post(url, json={}).json()["id"] == task["id"]
    assert client.get(f"/api/jobs/{job['id']}").json()["state"] == "COMPLETE"
    with session() as db:
        assert task["id"] in {t.id for t in queue.available(db, queue.settings(db))}
        assert queue.task_pool(db.get(Task, task["id"])) == "other"
        db.get(Task, task["id"]).status = "FAILED"
        db.commit()
    retry = client.post(url, json={}).json()
    assert retry["retry_of"] == task["id"] and retry["id"] != task["id"]


def test_quality_failure_cannot_change_pipeline_or_advance_job(client, finished_encode, monkeypatch):  # noqa: F811
    from worker.pipeline.stages import HANDLERS
    from worker.tasks import execute

    job, _, _ = finished_encode
    task = client.post(f"/api/jobs/{job['id']}/quality", json={}).json()
    monkeypatch.setitem(
        HANDLERS, "measure_quality", lambda ctx: (_ for _ in ()).throw(ValueError("no metrics"))
    )
    execute(task["id"])
    data = client.get(f"/api/jobs/{job['id']}").json()
    assert data["state"] == "COMPLETE" and data["quality"]["task"]["status"] == "FAILED"
    assert data["analysis"]["encoded_path"] == "encode/video.mkv"


def test_reencode_cancels_queued_scores_and_drops_old_results(client, finished_encode):  # noqa: F811
    job, _, _ = finished_encode
    old = client.post(f"/api/jobs/{job['id']}/quality", json={}).json()
    with session() as db:
        row = db.get(MovieJob, job["id"])
        row.analysis = {**row.analysis, "video_quality": {"encoded_path": "encode/video.mkv"}}
        db.commit()
    response = client.post(f"/api/jobs/{job['id']}/reencode", json={"crf": 18})
    assert response.status_code == 202, response.text
    assert "video_quality" not in response.json()["analysis"]
    assert response.json()["quality"] == {"available": False, "task": None, "result": None}
    with session() as db:
        assert db.get(Task, old["id"]).status == "CANCELLED"
    assert client.post(f"/api/tasks/{old['id']}/retry", json={}).status_code == 409


def test_no_quality_task_for_unvalidated_or_smoke_video(client, new_job):
    gate(new_job["id"], "COMPLETE")
    assert client.post(f"/api/jobs/{new_job['id']}/quality", json={}).status_code == 409
    with session() as db:
        assert not db.scalar(select(Task.id).where(Task.type == "measure_quality"))


def test_validation_queues_quality_once_without_waiting_for_it(client, finished_encode, monkeypatch):  # noqa: F811
    from worker.pipeline.stages import HANDLERS
    from worker.tasks import execute

    job, _, _ = finished_encode
    with session() as db:
        row = db.get(MovieJob, job["id"])
        row.state = "VALIDATING_ENCODE"
        from backend.app.services import enqueue

        task = enqueue(db, row)
        db.commit()
        task_id = task.id
    monkeypatch.setitem(HANDLERS, "validate", lambda ctx: None)
    execute(task_id)
    current = client.get(f"/api/jobs/{job['id']}").json()
    assert current["state"] == "WAITING_FOR_TRACK_SELECTION"
    assert current["quality"]["task"]["status"] == "QUEUED"
    assert (
        client.post(f"/api/jobs/{job['id']}/quality", json={}).json()["id"]
        == current["quality"]["task"]["id"]
    )
    monkeypatch.setitem(
        HANDLERS,
        "measure_quality",
        lambda ctx: (
            lambda db, row: setattr(
                row,
                "analysis",
                {**row.analysis, "video_quality": {"encoded_path": row.analysis["encoded_path"]}},
            )
        ),
    )
    execute(current["quality"]["task"]["id"])
    completed = client.get(f"/api/jobs/{job['id']}").json()
    assert completed["state"] == "WAITING_FOR_TRACK_SELECTION"
    assert completed["quality"]["task"]["status"] == "SUCCEEDED"


def test_running_quality_must_stop_before_reencode(client, finished_encode):  # noqa: F811
    job, _, _ = finished_encode
    task = client.post(f"/api/jobs/{job['id']}/quality", json={}).json()
    with session() as db:
        db.get(Task, task["id"]).status = "RUNNING"
        db.commit()
    assert client.post(f"/api/jobs/{job['id']}/reencode", json={"crf": 18}).status_code == 409


def test_quality_does_not_block_or_get_cancelled_by_remux(client, completed_job):
    from tests.test_source_choices import CHOICES

    task = client.post(f"/api/jobs/{completed_job}/quality", json={}).json()
    with session() as db:
        db.get(Task, task["id"]).status = "RUNNING"
        db.commit()
    response = client.post(f"/api/jobs/{completed_job}/remux", json={**CHOICES, "shared_revision": 1})
    assert response.status_code == 202, response.text
    with session() as db:
        assert db.get(Task, task["id"]).status == "RUNNING"
        assert not db.get(Task, task["id"]).cancel_requested
