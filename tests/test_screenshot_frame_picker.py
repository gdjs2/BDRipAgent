"""Real seek/decode coverage: original picture types, exact frame IDs, and shared capture."""

import os
import shutil
import subprocess
from io import BytesIO

import av
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from backend.app.screenshot_sharing import ensure_shared_screenshots
from shared.db import session
from shared.frame_preview_index import write_frame_preview_index
from shared.models import EncodeConfig, MovieJob, Screenshot, Task
from shared.paths import job_dir, write_json
from shared.screenshot_frames import frame_source
from tests.conftest import gate
from worker.adapters.screenshot_pool import read_pool
from worker.pipeline.validation import timeline
from worker.tasks import execute


@pytest.fixture(params=["libx264", "libx265"])
def picker(client, new_job, environment, request):
    source = environment.source_root / "Movie.mkv"
    source.unlink()

    def run(args):
        subprocess.run(list(map(str, args)), check=True, capture_output=True)

    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=8",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x192:rate=24000/1001:duration=8",
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-vf",
            "setpts=PTS+0.125/TB",
            "-c:a",
            "flac",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-g",
            "24",
            "-bf",
            "3",
            source,
        ]
    )
    workspace = job_dir(environment.workspace_root, new_job["id"])
    (workspace / "metadata").mkdir(parents=True, exist_ok=True)
    encoded = workspace / "encoded.mkv"
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        source,
        "-an",
        "-vf",
        "crop=320:160:0:16,setpts=PTS-STARTPTS",
        "-c:v",
        request.param,
        "-threads",
        "1",
        "-preset",
        "medium",
        "-g",
        "36",
        "-bf",
        "4",
    ]
    if request.param == "libx265":
        command += ["-x265-params", "pools=1:frame-threads=1:log-level=error"]
    run([*command, encoded])
    original_types, output_types, keys = [], [], []
    points = timeline(source, frame_types=original_types)
    encoded_points = timeline(encoded, frame_types=output_types, keyframes=keys)
    assert len(points) == len(encoded_points)
    np.save(workspace / "metadata/frames.npy", points)
    write_frame_preview_index(
        workspace / "metadata/preview.npz",
        source,
        encoded,
        points,
        encoded_points,
        original_types,
        output_types,
        keys,
    )
    write_json(workspace / "metadata/candidates.json", {"candidates": []})
    gate(new_job["id"], "COMPLETE")
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.source_size = source.stat().st_size
        job.source_mtime_ns = str(source.stat().st_mtime_ns)
        job.analysis = {
            **job.analysis,
            "video": {"width": 320, "height": 192, "color_space": "bt709"},
            "crop": {"left": 0, "right": 0, "top": 16, "bottom": 16},
            "encoded_path": "encoded.mkv",
            "source_frame_index": "metadata/frames.npy",
            "frame_preview_index": "metadata/preview.npz",
            "candidate_index": "metadata/candidates.json",
        }
        job.validation = {
            "valid": True,
            "metrics": {
                "source_frames": len(points),
                "source_first_pts": float(points[0]),
                "encoded_first_pts": float(encoded_points[0]),
            },
        }
        db.commit()
        descriptor = frame_source(environment, job)
    with av.open(str(source)) as container:
        original_types = [int(f.pict_type) for f in container.decode(video=0)]
    with av.open(str(encoded)) as container:
        encoded_types = [int(f.pict_type) for f in container.decode(video=0)]
    return new_job["id"], descriptor, original_types, encoded_types


def test_exact_frame_navigation_uses_original_and_encoded_b_types(client, picker):
    ident, source, original, encoded = picker
    base = f"/api/jobs/{ident}/screenshots/preview"
    response = client.get(base)
    assert response.status_code == 200, response.text
    info = response.json()
    assert info["frames"] == len(original)
    assert info["duration"] == pytest.approx(source.duration)
    manifest = client.get(info["playback"])
    assert manifest.status_code == 200 and "#EXT-X-ENDLIST" in manifest.text
    assert "audio=" not in manifest.text and "subtitle=" not in manifest.text
    v = info["version"]
    rows = client.get(base + "/frames", params={"v": v, "at": 2}).json()
    types = {1: "I", 2: "P", 3: "B"}
    for row in rows:
        number = row["frame_number"]
        assert row["source_type"] == types[original[number]]
        assert row["encoded_type"] == types[encoded[number]]
        assert row["eligible"] == (original[number] == encoded[number] == 3)
    common = [i for i, (a, b) in enumerate(zip(original, encoded, strict=True)) if a == b == 3]
    assert len(common) > 20
    number = common[len(common) // 2]
    inspected = client.get(base + "/frame", params={"v": v, "frame_number": number})
    assert inspected.status_code == 200, inspected.text
    frame = inspected.json()
    assert frame["time"] == pytest.approx(source.time_at(number))
    assert frame["eligible"] and frame["frame_number"] == number
    jpg = client.get(frame["image"])
    assert jpg.status_code == 200
    assert Image.open(BytesIO(jpg.content)).size == (320, 160)
    for direction, expected in [
        (-1, max(i for i in common if i < number)),
        (1, min(i for i in common if i > number)),
    ]:
        result = client.get(base + "/frame", params={"v": v, "frame_number": number, "direction": direction})
        assert result.status_code == 200, result.text
        assert result.json()["frame_number"] == expected
    timed = client.get(base + "/frame", params={"v": v, "at": source.time_at(number) + 0.001})
    assert timed.json()["frame_number"] == number
    assert client.get(base + "/frame", params={"v": v, "frame_number": len(original)}).status_code == 422
    assert client.get(base + "/frame", params={"v": "0" * 24, "frame_number": number}).status_code == 409


def test_capture_is_verified_idempotent_and_shared_without_changing_release(client, picker, environment):
    ident, source, original, encoded = picker
    base = f"/api/jobs/{ident}/screenshots/capture"
    rejected = next(i for i, (a, b) in enumerate(zip(original, encoded, strict=True)) if a != 3 or b != 3)
    assert client.post(base, json={"version": source.version, "frame_number": rejected}).status_code == 409
    number = next(i for i, (a, b) in enumerate(zip(original, encoded, strict=True)) if a == b == 3)
    response = client.post(base, json={"version": source.version, "frame_number": number})
    assert response.status_code == 202, response.text
    task = response.json()
    assert task["lane"] == "screenshots" and task["type"] == "capture_screenshot"
    assert client.post(base, json={"version": source.version, "frame_number": number}).status_code == 409
    execute(task["id"])
    with session() as db:
        done = db.get(Task, task["id"])
        assert done.status == "SUCCEEDED", done.error_message
        job = db.get(MovieJob, ident)
        assert job.state == "COMPLETE"
        rows = db.scalars(select(Screenshot).where(Screenshot.job_id == ident)).all()
        assert len(rows) == 1
        shot = rows[0]
        assert shot.info["source_frame_number"] == number
        assert shot.shortlisted and not shot.selected
        assert shot.info["origin"] == "manual"
        assert shot.info["picture_type"] == shot.info["encoded_picture_type"] == "B"
        assert shot.info["b_frames_verified"] and not shot.info.get("recommendation_rank")
        assert Image.open(job_dir(environment.workspace_root, ident) / shot.info["path"]).size == (320, 160)
        pool = read_pool(environment, job)
        assert pool["revision"] == 1 and len(pool["candidates"]) == 1
        peer = MovieJob(
            source_path=job.source_path,
            source_size=job.source_size,
            source_mtime_ns=job.source_mtime_ns,
            title="Peer encode",
            year=2026,
            release_name="Peer.2026-WiKi",
            state="COMPLETE",
            analysis_profile=job.analysis_profile,
            analysis={**job.analysis},
            validation={**job.validation},
            screenshot_policy={**job.screenshot_policy},
        )
        db.add(peer)
        db.flush()
        peer_id = peer.id
        peer_root = job_dir(environment.workspace_root, peer_id)
        shutil.copytree(job_dir(environment.workspace_root, ident), peer_root)
        peer.analysis = {**peer.analysis, "screenshot_shared_revision": 0, "screenshot_shared_seen": []}
        db.commit()
        ensure_shared_screenshots(db)
        db.commit()
        pending = db.scalar(select(Task).where(Task.job_id == peer_id, Task.type == "sync_screenshots"))
        assert pending is not None
        peer_task = pending.id
    execute(peer_task)
    with session() as db:
        assert db.get(Task, peer_task).status == "SUCCEEDED", db.get(Task, peer_task).error_message
        shared = db.scalar(select(Screenshot).where(Screenshot.job_id == peer_id))
        assert shared and shared.info["source_frame_number"] == number and shared.shortlisted
    retry = client.post(base, json={"version": source.version, "frame_number": number}).json()
    execute(retry["id"])
    with session() as db:
        assert db.get(Task, retry["id"]).status == "SUCCEEDED"
        assert len(db.scalars(select(Screenshot).where(Screenshot.job_id == ident)).all()) == 1
        assert read_pool(environment, db.get(MovieJob, ident))["revision"] == 1


def test_stale_or_out_of_range_frame_cannot_be_captured(client, picker):
    ident, source, _, _ = picker
    url = f"/api/jobs/{ident}/screenshots/capture"
    assert client.post(url, json={"version": "0" * 24, "frame_number": 1}).status_code == 409
    assert (
        client.post(url, json={"version": source.version, "frame_number": len(source.points)}).status_code
        == 422
    )
    assert client.post(url, json={"version": source.version, "frame_number": 1.5}).status_code == 422


def test_index_avoids_metadata_decoding_and_reuses_adjacent_images(client, picker, monkeypatch):
    from backend.app import screenshot_preview
    from shared import screenshot_frames

    ident, source, original, encoded = picker
    monkeypatch.setattr(
        screenshot_frames, "decode_window", lambda *a, **k: pytest.fail("Metadata decoded video")
    )
    decode = screenshot_preview.decode_window
    reads = []

    def record(path, *args, **kwargs):
        reads.append(path)
        return decode(path, *args, **kwargs)

    monkeypatch.setattr(screenshot_preview, "decode_window", record)
    base = f"/api/jobs/{ident}/screenshots/preview"
    assert client.get(base).json()["indexed"]
    assert client.get(base + "/frames", params={"v": source.version, "at": 3}).status_code == 200
    assert reads == []
    common = [
        i for i, (a, b) in enumerate(zip(original, encoded, strict=True)) if a == b == 3 and 48 <= i < 60
    ]
    assert len(common) >= 2
    for number in common[:2]:
        response = client.get(base + "/frame", params={"v": source.version, "frame_number": number})
        assert response.status_code == 200, response.text
        assert response.json()["eligible"]
    assert reads == [source.encoded]  # One encoded seek prepares the neighboring stills; no source decoding.
    for number in common[:2]:
        response = client.get(base + "/frame", params={"v": source.version, "frame_number": number})
        assert response.status_code == 200
    assert reads == [source.encoded]


def test_existing_job_indexing_is_idempotent_and_reuses_source_for_peer(
    client, picker, environment, monkeypatch
):
    from worker.adapters import frame_preview

    ident, source, _, _ = picker
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {k: v for k, v in job.analysis.items() if k != "frame_preview_index"}
        analysis, validation = dict(job.analysis), dict(job.validation)
        db.commit()
    reads = []
    decode = frame_preview.timeline

    def record(path, *args, **kwargs):
        reads.append(path)
        return decode(path, *args, **kwargs)

    monkeypatch.setattr(frame_preview, "timeline", record)
    base = f"/api/jobs/{ident}/screenshots/preview"
    assert not client.get(base).json()["indexed"]
    first = client.post(base + "/prepare", json={}).json()
    assert first == client.post(base + "/prepare", json={}).json()
    execute(first["task_id"])
    with session() as db:
        assert db.get(Task, first["task_id"]).status == "SUCCEEDED", db.get(
            Task, first["task_id"]
        ).error_message
        assert db.get(MovieJob, ident).state == "COMPLETE"
    assert client.get(base).json()["indexed"]
    assert client.post(base + "/prepare", json={}).json() == {"indexed": True}
    assert reads == [source.source, source.encoded]
    peer = client.post("/api/jobs", json={"source_path": "Movie.mkv", "title": "Peer", "year": 2026}).json()
    gate(peer["id"], "COMPLETE")
    workspace = job_dir(environment.workspace_root, peer["id"])
    shutil.copytree(job_dir(environment.workspace_root, ident), workspace, dirs_exist_ok=True)
    with session() as db:
        job = db.get(MovieJob, peer["id"])
        job.analysis, job.validation = analysis, validation
        db.commit()
    response = client.post(f"/api/jobs/{peer['id']}/screenshots/preview/prepare", json={})
    assert response.status_code == 200, response.text
    execute(response.json()["task_id"])
    with session() as db:
        assert db.get(Task, response.json()["task_id"]).status == "SUCCEEDED", db.get(
            Task, response.json()["task_id"]
        ).error_message
    assert reads == [source.source, source.encoded, workspace / "encoded.mkv"]


def test_replaced_encode_cannot_reuse_index_and_unindexed_navigation_still_works(client, picker):
    ident, source, original, encoded = picker
    before = source.encoded.stat()
    os.utime(source.encoded, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000))
    info = client.get(f"/api/jobs/{ident}/screenshots/preview").json()
    assert info["version"] != source.version
    assert not info["indexed"]
    result = client.get(
        f"/api/jobs/{ident}/screenshots/preview/frame",
        params={"v": info["version"], "frame_number": 0, "direction": 1},
    )
    assert result.status_code == 200, result.text
    expected = next(i for i, (a, b) in enumerate(zip(original, encoded, strict=True)) if a == b == 3)
    assert result.json()["frame_number"] == expected


def test_validation_saves_complete_index_in_its_existing_decode(picker, environment, monkeypatch):
    import hashlib
    import json

    from worker.adapters import frame_preview
    from worker.adapters.media import video_metadata
    from worker.pipeline.stages import validate
    from worker.runtime import TaskContext

    ident, source, original, encoded = picker

    def metadata(path):
        value = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return video_metadata(json.loads(value.stdout))

    output = metadata(source.encoded)
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {**job.analysis, "video": metadata(source.source)}
        db.add(
            EncodeConfig(
                job_id=ident,
                data={
                    "profile_snapshot": {
                        "codec": "x265" if output["codec"] == "hevc" else "x264",
                        "bit_depth": output["bit_depth"],
                    }
                },
            )
        )
        task = Task(
            job_id=ident,
            type="validate",
            stage="VALIDATING_ENCODE",
            status="RUNNING",
            run_token="index-test",
            log_path="logs/index-test.log",
        )
        db.add(task)
        db.commit()
        task_id = task.id
    reads = []
    decode = frame_preview.timeline

    def record(path, *args, **kwargs):
        reads.append(path.resolve())
        return decode(path, *args, **kwargs)

    monkeypatch.setattr(frame_preview, "timeline", record)
    ctx = TaskContext(task_id, "index-test")
    try:
        result = validate(ctx)
        with session() as db:
            job = db.get(MovieJob, ident)
            result(db, job)
            assert job.validation["valid"], job.validation["errors"]
            assert (
                job.validation["encoded_identity"]["sha256"]
                == hashlib.sha256(source.encoded.read_bytes()).hexdigest()
            )
            db.commit()
            saved = frame_source(environment, job)
    finally:
        ctx.close()
    assert reads == [source.source, source.encoded]
    assert saved.preview is not None
    assert saved.preview.source_types.tolist() == original
    assert saved.preview.encoded_types.tolist() == encoded
