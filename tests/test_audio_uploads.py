import io
import json
import wave
from copy import deepcopy

import pytest

from shared.db import session
from shared.models import MovieJob, Task
from shared.tracks import FLAG_NAMES
from tests.test_source_choices import CHOICES, read, ready, save
from tests.test_source_sharing import peer
from worker.tasks import execute


def wav_bytes(frequency=440):
    import math
    import struct

    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(
            b"".join(
                struct.pack("<h", int(10000 * math.sin(2 * math.pi * frequency * n / 16000)))
                for n in range(20 * 16000)
            )
        )
    return output.getvalue()


@pytest.fixture
def audio():
    return wav_bytes()


def upload(client, job_id, content, filename="Japanese commentary.wav"):
    return client.post(
        f"/api/jobs/{job_id}/audio/uploads",
        params={"filename": filename},
        content=content,
        headers={"Content-Type": "application/octet-stream"},
    )


def audio_ready(job_id):
    ready(job_id)
    with session() as db:
        job = db.get(MovieJob, job_id)
        analysis = deepcopy(job.analysis)
        analysis["video"]["duration"] = 20
        for track in analysis["tracks"]:
            if track["kind"] == "audio":
                track["audio_analysis"] = {
                    "method": "local metadata and signal analysis",
                    "samples": [],
                    "limitations": [],
                    "attempted_starts": [],
                }
        job.analysis = analysis
        db.commit()


def mock_agent(monkeypatch, *, fail=False, language="ja"):
    from worker.adapters import audio_review, track_review

    monkeypatch.setattr(
        audio_review,
        "behavior",
        lambda: {
            "integrations": {"audio_review": {"transcription": False, "sample_count": 1, "sample_seconds": 5}}
        },
    )

    def review(ctx):
        if fail:
            raise RuntimeError("Review service unavailable")
        inventory = json.loads(
            (
                ctx.settings.cache_root / "agent" / ctx.job.id / ctx.task_id / "tracks/inventory.json"
            ).read_text()
        )
        tracks = inventory["tracks"]

        def samples(t):
            return [s["id"] for s in t.get("audio_analysis", {}).get("samples", [])]

        assert all(samples(t) for t in tracks if t.get("origin") == "upload")
        return {
            "tracks": [
                {
                    "track_id": t["track_id"],
                    "description": "Sampled dialogue with a commentary role.",
                    "flags": {**dict.fromkeys(FLAG_NAMES, False), "commentary": t.get("origin") == "upload"},
                    "flag_explanation": "Based on local sample evidence, not the filename.",
                    "confidence": "high",
                    "language_code": language if t.get("origin") == "upload" else None,
                    "evidence_sample_ids": samples(t),
                }
                for t in tracks
            ],
            "audio_comparison": {
                "summary": "Compared supplied tracks.",
                "distinctions": [
                    {
                        "track_id": t["track_id"],
                        "compared_with": [p["track_id"] for p in tracks if p != t],
                        "difference": "Alternate commentary audio.",
                        "evidence_sample_ids": samples(t),
                        "resolved": True,
                    }
                    for t in tracks
                ],
                "needs_more": False,
                "next_track_ids": [],
                "question": "",
            },
        }

    monkeypatch.setattr(track_review, "review", review)


def test_batch_review_sharing_properties_selection_removal_and_download(
    client, new_job, environment, monkeypatch, audio
):
    ident = new_job["id"]
    other = peer(client)["id"]
    for job_id in (ident, other):
        audio_ready(job_id)
    first = upload(client, ident, audio)
    assert first.status_code == 201, first.text
    upload_id = first.json()["upload_id"]
    second = upload(client, ident, wav_bytes(550), "French.wav")
    assert second.status_code == 201, second.text
    duplicate = upload(client, other, audio)
    assert duplicate.json() == {"upload_id": upload_id, "duplicate": True}
    assert len(read(client, other)["audio_uploads"]) == 2
    assert len(read(client, ident)["tracks"]) == 4  # Quarantined until the agent succeeds.
    assert save(client, ident, CHOICES).status_code == 409
    queued = client.post(f"/api/jobs/{ident}/audio/review", json={})
    assert queued.status_code == 202, queued.text
    task_id = queued.json()["task_id"]
    assert save(client, other, CHOICES).status_code == 409
    assert upload(client, other, audio).status_code == 409
    assert client.get(f"/api/jobs/{other}/audio/uploads/{upload_id}/download").content == audio
    mock_agent(monkeypatch)
    execute(task_id)
    result = read(client, other)
    assert {item["status"] for item in result["audio_uploads"]} == {"SUCCEEDED"}, result["audio_uploads"]
    added = [t for t in result["tracks"] if t["info"].get("origin") == "upload"]
    assert len(added) == 2 and all(t["kind"] == "audio" for t in added)
    assert result["track_selection"] is None
    for track in added:
        info = track["info"]
        assert info["language"] == "ja" and info["audio_language_confident"]
        assert info["commentary"] is True and info["channels"] == 1
        assert info["sample_rate"] == 16000
        assert info["suggested_name"].startswith("Japanese LPCM")
        assert info["audio_analysis"]["samples"]
        assert (environment.workspace_root / info["upload_path"]).is_file()
        assert client.get(f"/api/jobs/{ident}/tracks/{track['track_id']}/download").content
    tid = added[0]["track_id"]
    selected = save(client, ident, {"audio_track_ids": [tid, 4], "subtitle_track_ids": [9]})
    assert selected.status_code == 200, selected.text
    assert read(client, other)["track_selection"]["audio_track_ids"] == [tid, 4]
    removed = client.delete(f"/api/jobs/{other}/audio/uploads/{upload_id}")
    assert removed.status_code == 200, removed.text
    for job_id in (ident, other):
        current = read(client, job_id)
        assert tid not in [t["track_id"] for t in current["tracks"]]
        assert current["track_selection"]["audio_track_ids"] == [4]
        assert current["subtitle_discovery"]["review_required"]
    assert client.delete(f"/api/jobs/{ident}/audio/uploads/{upload_id}").status_code == 200
    client.headers.clear()
    assert upload(client, ident, audio).status_code == 401
    assert client.get(f"/api/jobs/{ident}/audio/uploads/{upload_id}/download").status_code == 401


def test_failed_review_stays_quarantined_and_retry_reuses_files(client, new_job, monkeypatch, audio):
    ident = new_job["id"]
    audio_ready(ident)
    upload(client, ident, audio)
    task_id = client.post(f"/api/jobs/{ident}/audio/review", json={}).json()["task_id"]
    mock_agent(monkeypatch, fail=True)
    execute(task_id)
    result = read(client, ident)
    assert result["audio_uploads"][0]["status"] == "FAILED"
    assert "Review service unavailable" in result["audio_uploads"][0]["error"]
    assert len(result["tracks"]) == 4
    mock_agent(monkeypatch, language=None)
    retry = client.post(f"/api/tasks/{task_id}/retry", json={})
    assert retry.status_code == 202, retry.text
    execute(retry.json()["id"])
    result = read(client, ident)
    assert result["audio_uploads"][0]["status"] == "SUCCEEDED", result["audio_uploads"]
    track = next(t for t in result["tracks"] if t["info"].get("origin") == "upload")
    assert track["info"]["language"] == "und" and not track["info"]["audio_language_confident"]
    assert (
        save(client, ident, {"audio_track_ids": [track["track_id"]], "subtitle_track_ids": []}).status_code
        == 409
    )
    assert (
        save(
            client,
            ident,
            {
                "subtitle_track_ids": [],
                "audio_track_ids": [track["track_id"]],
                "track_languages": {str(track["track_id"]): "ja"},
            },
        ).status_code
        == 200
    )


@pytest.mark.parametrize(
    "filename,content",
    [("../bad.wav", b"bad"), ("wrong.txt", b"bad"), ("empty.wav", b""), ("fake.wav", b"not audio")],
)
def test_invalid_audio_rejected_without_retained_files(client, new_job, environment, filename, content):
    audio_ready(new_job["id"])
    response = upload(client, new_job["id"], content, filename)
    assert response.status_code == 409, response.text
    assert read(client, new_job["id"])["audio_uploads"] == []
    assert not list(environment.workspace_root.glob("uploaded-audio/*/*/*"))


def test_audio_size_limit_state_and_cancel_remove(client, new_job, environment, monkeypatch, audio):
    from backend.app import audio_uploads

    ident = new_job["id"]
    assert upload(client, ident, audio).status_code == 409
    audio_ready(ident)
    monkeypatch.setattr(audio_uploads, "MAX_UPLOAD_BYTES", 100)
    assert upload(client, ident, audio).status_code == 413
    monkeypatch.setattr(audio_uploads, "MAX_UPLOAD_BYTES", 16 * 1024**3)
    upload_id = upload(client, ident, audio).json()["upload_id"]
    task_id = client.post(f"/api/jobs/{ident}/audio/review", json={}).json()["task_id"]
    assert client.delete(f"/api/jobs/{ident}/audio/uploads/{upload_id}").status_code == 409
    assert client.post(f"/api/tasks/{task_id}/cancel", json={}).status_code == 200
    assert client.delete(f"/api/jobs/{ident}/audio/uploads/{upload_id}").status_code == 200
    assert not read(client, ident)["audio_uploads"]
    assert client.post(f"/api/tasks/{task_id}/retry", json={}).status_code == 409
    assert list(environment.workspace_root.glob("uploaded-audio/*/*/original.wav"))


def test_reviewed_audio_reaches_final_mux_without_reencoding(client, environment, monkeypatch, audio):
    import shutil
    import subprocess

    from sqlalchemy import select

    from shared.models import EncodeConfig
    from worker.adapters.media import video_metadata

    source = environment.source_root / "Movie.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=64x64:rate=1:duration=20",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(source),
        ],
        check=True,
    )
    original = source.read_bytes()
    created = client.post(
        "/api/jobs", json={"source_path": source.name, "title": "Audio import", "year": 2026}
    )
    assert created.status_code == 201, created.text
    ident = created.json()["id"]
    audio_ready(ident)
    mock_agent(monkeypatch)
    upload(client, ident, audio)
    execute(client.post(f"/api/jobs/{ident}/audio/review", json={}).json()["task_id"])
    track = next(t for t in read(client, ident)["tracks"] if t["info"].get("origin") == "upload")
    workspace = environment.workspace_root / ident
    shutil.copyfile(source, workspace / "encoded.mkv")
    with session() as db:
        job = db.get(MovieJob, ident)
        job.state = "WAITING_FOR_TRACK_SELECTION"
        job.validation = {"valid": True, "metrics": {"source_first_pts": 0, "encoded_first_pts": 0}}
        job.analysis = {
            **job.analysis,
            "encoded_path": "encoded.mkv",
            "crop": dict.fromkeys(("left", "top", "right", "bottom"), 0),
            "video": video_metadata(
                json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-show_format",
                            "-show_streams",
                            "-of",
                            "json",
                            str(source),
                        ]
                    )
                )
            ),
        }
        db.add(EncodeConfig(job_id=ident, data={"profile_snapshot": {"codec": "x264", "bit_depth": 8}}))
        db.commit()
    selected = save(client, ident, {"audio_track_ids": [track["track_id"]], "subtitle_track_ids": []})
    assert selected.status_code == 200, selected.text
    with session() as db:
        task_id = db.scalar(select(Task.id).where(Task.job_id == ident, Task.type == "prepare_tracks"))
    execute(task_id)
    result = read(client, ident)
    prepared = result["analysis"].get("prepared_tracks")
    assert prepared, result["tasks"]
    assert len(prepared) == 1 and prepared[0]["path"].endswith(".mka")
    assert "timestamps" not in prepared[0]
    with session() as db:
        task_id = db.scalar(select(Task.id).where(Task.job_id == ident, Task.type == "mux"))
    execute(task_id)
    result = read(client, ident)
    assert next(t for t in result["tasks"] if t["id"] == task_id)["status"] == "SUCCEEDED", result["tasks"]
    final = environment.completed_root / result["analysis"]["final_path"]
    inspection = json.loads(subprocess.check_output(["mkvmerge", "-J", str(final)]))
    assert [t["type"] for t in inspection["tracks"]] == ["video", "audio"]
    properties = inspection["tracks"][1]["properties"]
    assert properties["language_ietf"] == "ja" and properties["flag_commentary"]
    decoded = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(final), "-map", "0:a:0", "-f", "s16le", "pipe:1"]
    )
    with wave.open(io.BytesIO(audio)) as original_audio:
        assert decoded == original_audio.readframes(original_audio.getnframes())
    assert source.read_bytes() == original


def test_audio_ids_are_reserved_before_subtitle_uploads_and_staging_is_removable(client, new_job, audio):
    from tests.test_subtitle_uploads import registered_upload

    ident = new_job["id"]
    audio_ready(ident)
    upload_id = upload(client, ident, audio).json()["upload_id"]
    assert client.delete(f"/api/jobs/{ident}/audio/uploads/{upload_id}").status_code == 200
    upload_id = upload(client, ident, audio).json()["upload_id"]
    client.post(f"/api/jobs/{ident}/audio/review", json={})
    reserved = read(client, ident)["audio_uploads"][0]["track_id"]
    subtitle = registered_upload(client, ident).json()["track"]
    assert subtitle["track_id"] > reserved
