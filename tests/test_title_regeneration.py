"""Native remux/release regression; all media, state and caches are disposable."""

import hashlib
import json
import shutil
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app import queue
from backend.app.services import enqueue
from shared.config import profiles
from shared.db import session
from shared.models import Artifact, EncodeConfig, MovieJob, Screenshot, Task, TrackSelection, now
from shared.naming import release_name
from worker.adapters.release_runner import METADATA_SCHEMA, metadata_provider
from worker.pipeline.artifact_archives import ensure_archives
from worker.pipeline.stages import HANDLERS
from worker.tasks import execute

NATIVE_TOOLS = (
    all(shutil.which(tool) for tool in ("ffmpeg", "mkvmerge", "mediainfo"))
    and Path("/opt/crf-studio/.venv/bin/python").exists()
)
OLD_TITLE = "Native Movie"
NEW_TITLE = "Alternate Native Movie"
IMDB_ID = "tt0133093"
DETAILS = {
    "source": "Synthetic Blu-ray fixture",
    "chinese_name": "Native fixture",
    "extra_description": "",
    "movie_description": "Synthetic fixture description.",
    "poster_url": "",
    "tracker": "https://tracker.example/announce?passkey=fixture",
    "upload_screenshots": False,
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native_video(settings, path, codec, *, source=None):
    command = [settings.ffmpeg_bin, "-hide_banner", "-nostdin", "-y"]
    command += (
        ["-i", str(source)] if source else ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=2"]
    )
    command += ["-an", "-c:v", "lib" + codec, "-preset", "ultrafast", "-threads", "1"]
    if codec == "x264":
        command += ["-bf", "3", "-x264-params", "b-adapt=0:scenecut=0:keyint=48:min-keyint=48"]
    else:
        command += [
            "-pix_fmt",
            "yuv420p10le",
            "-x265-params",
            "pools=1:frame-threads=1:bframes=3:b-adapt=0:scenecut=0:keyint=48:min-keyint=48:weightp=1:weightb=1",
        ]
    result = subprocess.run([*command, str(path)], check=True, capture_output=True, text=True)
    return result.stderr


def frame_inventory(path):
    import av

    with av.open(str(path)) as container:
        return [
            (float(frame.pts * frame.time_base), int(frame.pict_type)) for frame in container.decode(video=0)
        ]


def prepared_variant(client, settings, source, profile, ordinal):
    created = client.post(
        "/api/jobs",
        json={"source_path": source.name, "title": OLD_TITLE, "year": 2026, "analysis_profile": profile},
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    workspace = settings.workspace_root / job_id
    encoded = workspace / "encode" / "fixture" / "retained-video.mkv"
    encoded.parent.mkdir()
    codec = profiles()[profile]["codec"]
    log = native_video(settings, encoded, codec, source=source)
    from worker.adapters.media import video_metadata

    metadata = video_metadata(
        json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(source)]
            )
        )
    )
    original_frames, encoded_frames = frame_inventory(source), frame_inventory(encoded)
    assert len(original_frames) == len(encoded_frames) == 48
    matching = [
        index
        for index, (original, output) in enumerate(zip(original_frames, encoded_frames, strict=True))
        if original[1] == output[1] == 3 and abs(original[0] - output[0]) <= 0.001
    ]
    selected = matching[ordinal * 2 : ordinal * 2 + 2]
    assert len(selected) == 2
    name = release_name(OLD_TITLE, 2026, codec)
    with session() as db:
        job = db.get(MovieJob, job_id)
        for task in db.scalars(select(Task).where(Task.job_id == job_id)):
            task.status = "SUCCEEDED"
        db.flush()
        job.imdb_id = IMDB_ID
        job.imdb_metadata = {
            "imdb_id": IMDB_ID,
            "title": OLD_TITLE,
            "year": 2026,
            "title_options": [{"title": OLD_TITLE}, {"title": NEW_TITLE}],
        }
        job.release_name = name
        job.state = "REMUXING"
        job.analysis = {
            "video": metadata,
            "crop": {"top": 0, "bottom": 0, "left": 0, "right": 0},
            "tracks": [],
            "prepared_tracks": [],
            "original_languages": [],
            "encoded_path": str(encoded.relative_to(workspace)),
            "screenshot_selection": {"candidate_ids": [1, 2], "count": 2},
            "remux_revision": {"id": "initial-fixture", "reuse_screenshots": True},
        }
        job.validation = {
            "valid": True,
            "metrics": {
                "source_first_pts": original_frames[0][0],
                "encoded_first_pts": encoded_frames[0][0],
                "source_duration": 2,
                "source_frames": len(original_frames),
                "encoded_frames": len(encoded_frames),
            },
        }
        task = Task(
            job_id=job_id,
            type="encode",
            stage="ENCODING",
            status="SUCCEEDED",
            finished_at=now(),
            progress=100,
        )
        db.add(task)
        db.flush()
        task.log_path = f"logs/{task.id}.log"
        (workspace / task.log_path).write_text(log)
        db.add(
            Artifact(
                job_id=job_id,
                task_id=task.id,
                artifact_type="ENCODED_VIDEO",
                storage="workspace",
                path=job.analysis["encoded_path"],
                size=encoded.stat().st_size,
            )
        )
        db.add(
            EncodeConfig(
                job_id=job_id,
                data={"codec": codec, "profile": profile, "crf": 18, "profile_snapshot": profiles()[profile]},
            )
        )
        db.add(TrackSelection(job_id=job_id, audio_track_ids=[], subtitle_track_ids=[]))
        for candidate_id, index in enumerate(selected, 1):
            db.add(
                Screenshot(
                    job_id=job_id,
                    candidate_id=candidate_id,
                    selected=True,
                    shortlisted=True,
                    info={
                        "source_frame_number": index + 1,
                        "source_total_frames": len(original_frames),
                        "source_pts_seconds": original_frames[index][0],
                        "timeline_seconds": original_frames[index][0],
                        "picture_type": "B",
                        "encoded_picture_type": "B",
                        "b_frames_verified": True,
                    },
                )
            )
        enqueue(db, job)
        db.commit()
    metadata = workspace / "release-cache" / "movie-metadata.json"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(
        json.dumps(
            {
                "schema_version": METADATA_SCHEMA,
                "provider": metadata_provider(),
                "imdb_id": IMDB_ID,
                "metadata": {
                    "name": OLD_TITLE,
                    "year": 2026,
                    "genre": "Drama",
                    "rating": "7.0/10 (100 votes)",
                    "imdb_url": f"https://www.imdb.com/title/{IMDB_ID}/",
                    "release_date": "1999-03-31",
                    "plot": "Synthetic fixture plot.",
                    "poster_url": "",
                },
            }
        )
    )
    return job_id, encoded


def queued(job_id, kind=None):
    with session() as db:
        query = select(Task).where(Task.job_id == job_id, Task.status == "QUEUED")
        if kind:
            query = query.where(Task.type == kind)
        task = db.scalar(query.order_by(Task.created_at))
        assert task is not None, [
            (row.type, row.status, row.error_message) for row in db.scalars(select(Task))
        ]
        return task.id


def succeed(task_id, settings):
    execute(task_id)
    with session() as db:
        task = db.get(Task, task_id)
        log = settings.workspace_root / task.job_id / task.log_path
        if task.status != "SUCCEEDED":
            pytest.fail(f"{task.error_message}\n{log.read_text()[-6000:]}")


def snapshot(client, job_id):
    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()


def verify_release(settings, job, previous):
    name = job["release_name"]
    assert name.startswith("Alternate.Native.Movie.2026.")
    final = settings.completed_root / job["analysis"]["final_path"]
    inspection = json.loads(
        subprocess.run(
            [settings.mkvmerge_bin, "-J", str(final)], check=True, capture_output=True, text=True
        ).stdout
    )
    assert final.name == name + ".mkv"
    assert inspection["container"]["properties"]["title"] == NEW_TITLE + " (2026)"
    result = job["analysis"]["release_result"]
    assert result["bundle_path"] != previous["analysis"]["release_result"]["bundle_path"]
    bundle = settings.artifacts_root / result["bundle_path"]
    package = settings.artifacts_root / result["package_path"]
    assert package.name == name
    assert {path.name for path in package.iterdir()} == {name + suffix for suffix in (".mkv", ".nfo", ".md5")}
    assert name in (package / (name + ".nfo")).read_bytes().decode("cp437")
    assert (package / (name + ".md5")).read_text().strip() == (
        hashlib.md5((package / (name + ".mkv")).read_bytes()).hexdigest() + "  " + name + ".mkv"
    )
    assert NEW_TITLE in (bundle / (name + ".bbcode.txt")).read_text()
    subprocess.run(
        [
            settings.bdrip_python,
            "-c",
            "from pathlib import Path; import sys; from torf import Torrent; "
            "from bdrip.release.torrent import verify_torrent; "
            "torrent=Torrent.read(sys.argv[1]); assert torrent.private; "
            "assert torrent.name == sys.argv[3]; "
            "assert {Path(str(p)).name for p in torrent.files} == "
            "{sys.argv[3]+suffix for suffix in ('.mkv','.nfo','.md5')}; "
            "assert verify_torrent(Path(sys.argv[1]),Path(sys.argv[2]))",
            str(bundle / (name + ".torrent")),
            str(package),
            name,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    archive = settings.artifacts_root / result["archive_path"]
    assert archive.name == name + ".artifacts.zip"
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.testzip() is None
        assert any(path.endswith("/" + name + ".mkv") for path in zipped.namelist())
        assert all("Native.Movie.2026" in path for path in zipped.namelist())
        assert all("[ART] Native.Movie.2026" not in path for path in zipped.namelist())
    assert {path.suffix for path in bundle.iterdir()} >= {".torrent", ".txt", ".zip"}
    return result


@pytest.mark.skipif(not NATIVE_TOOLS, reason="Requires the native worker image and pinned release renderer")
def test_source_title_regenerates_completed_and_inflight_release_without_encoding(environment, monkeypatch):
    from backend.app.job_title import reconcile_pending_titles
    from backend.app.main import app

    # No lifespan daemon or Celery dispatcher: drive only this temporary database's
    # durable title requests and ordinary handlers at controlled stage boundaries.
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {environment.api_token}"
    environment.worker_pool = "all"
    source = environment.source_root / "NativeFixture.mkv"
    native_video(environment, source, "x264")
    source_hash = sha256(source)
    variants = [
        prepared_variant(client, environment, source, profile, ordinal)
        for ordinal, profile in enumerate(("x264-live", "x265-live"))
    ]
    encoded_hashes = {job_id: sha256(path) for job_id, path in variants}
    ids = [job_id for job_id, _ in variants]
    assert client.patch("/api/system/settings", json={"generate_artifact_archives": True}).status_code == 200
    for job_id in ids:
        succeed(queued(job_id, "mux"), environment)
        succeed(queued(job_id, "render_screenshots"), environment)
    response = client.post(f"/api/jobs/{ids[0]}/release", json=DETAILS)
    assert response.status_code == 202, response.text
    succeed(queued(ids[0], "generate_release"), environment)
    with session() as db:
        ensure_archives(db)
        db.commit()
    succeed(queued(ids[0], "archive_artifacts"), environment)
    before_completed = snapshot(client, ids[0])
    with session() as db:
        old_comparison_hashes = {
            row.id: sha256(environment.workspace_root / row.job_id / row.info["comparisons"]["encode"])
            for row in db.scalars(select(Screenshot).where(Screenshot.job_id.in_(ids)))
        }
        original_encode_ids = set(db.scalars(select(Task.id).where(Task.type == "encode")))

    started, finish = Event(), Event()
    original_generate = HANDLERS["generate_release"]

    def running_old_release(ctx):
        assert ctx.job.title == OLD_TITLE
        started.set()
        assert finish.wait(30)
        return original_generate(ctx)

    running_task_id = queued(ids[1], "generate_release")
    with monkeypatch.context() as patch:
        patch.setitem(HANDLERS, "generate_release", running_old_release)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(execute, running_task_id)
            try:
                assert started.wait(10)
                with session() as db:
                    before_token = db.get(Task, running_task_id).run_token
                changed = client.patch(f"/api/jobs/{ids[0]}/title", json={"title": NEW_TITLE})
                assert changed.status_code == 200, changed.text
                assert all(snapshot(client, job_id)["title"] == NEW_TITLE for job_id in ids)
                with session() as db:
                    running = db.get(Task, running_task_id)
                    assert running.status == "RUNNING" and running.run_token == before_token
                    assert not running.cancel_requested
                    assert db.get(MovieJob, ids[1]).title == OLD_TITLE
                    reconcile_pending_titles(db)
                    db.commit()
                    assert db.get(MovieJob, ids[1]).title == OLD_TITLE
            finally:
                finish.set()
            future.result(timeout=30)
    with session() as db:
        task = db.get(Task, running_task_id)
        if task.status != "SUCCEEDED":
            log = (environment.workspace_root / ids[1] / task.log_path).read_text()
            pytest.fail(f"{task.error_message}\n{log[-6000:]}")
        old_release = db.get(MovieJob, ids[1]).analysis["release_result"]
        assert " [ART] Native.Movie.2026" in old_release["bundle_path"]
    before_running = {"analysis": {"release_result": old_release}}

    for _ in range(24):
        with session() as db:
            reconcile_pending_titles(db)
            ensure_archives(db)
            db.commit()
            work = queue.available(db, queue.settings(db))
            next_id = work[0].id if work else None
            next_type = work[0].type if work else None
            next_job_id = work[0].job_id if work else None
        if next_id:
            succeed(next_id, environment)
            if next_type == "generate_release":
                # The original dispatcher may take another tick to enqueue ZIP
                # work. A complete release alone must not finish the title intent.
                with session() as db:
                    reconcile_pending_titles(db)
                    db.commit()
                    job = db.get(MovieJob, next_job_id)
                    assert job.state == "COMPLETE"
                    assert not job.analysis["release_result"].get("archive_path")
                    assert job.analysis["title_change"]["phase"] == "applying"
            continue
        results = [snapshot(client, job_id) for job_id in ids]
        if all(
            job["state"] == "COMPLETE" and job["analysis"]["release_result"].get("archive_path")
            for job in results
        ):
            break
    else:
        raise AssertionError("Source-wide title regeneration did not finish")

    for job, previous in zip(results, (before_completed, before_running), strict=True):
        verify_release(environment, job, previous)
        assert job["analysis"]["title_change"]["phase"] == "applied"
    with session() as db:
        assert set(db.scalars(select(Task.id).where(Task.type == "encode"))) == original_encode_ids
        assert not db.scalar(select(Task.id).where(Task.status.in_(["QUEUED", "RUNNING", "FAILED"])))
        for row in db.scalars(select(Screenshot).where(Screenshot.job_id.in_(ids))):
            rendered = environment.workspace_root / row.job_id / row.info["comparisons"]["encode"]
            assert sha256(rendered) != old_comparison_hashes[row.id]
            artifact = db.scalar(
                select(Artifact).where(
                    Artifact.job_id == row.job_id, Artifact.path == row.info["comparisons"]["encode"]
                )
            )
            assert artifact.info["overlay_label"].startswith("Alternate.Native.Movie.")
    assert {job_id: sha256(path) for job_id, path in variants} == encoded_hashes
    assert sha256(source) == source_hash
    client.close()
