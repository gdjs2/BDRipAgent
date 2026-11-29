"""Streamed, source-shared audio imports quarantined until agent review completes."""

import hashlib
from pathlib import Path
from uuid import uuid4

import av
from fastapi import HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from backend.app import queue
from backend.app.track_choices import source_key, source_peers
from shared.config import get_settings
from shared.db import session
from shared.models import MovieJob, SourceTrackChoices, Task, now
from shared.paths import contained
from shared.state import TRACK_EDIT_STAGES, Stage
from shared.tracks import track_analysis_complete

MAX_UPLOAD_BYTES = 16 * 1024**3
EXTENSIONS = {
    ".ac3",
    ".eac3",
    ".ec3",
    ".dts",
    ".dtshd",
    ".thd",
    ".truehd",
    ".flac",
    ".wav",
    ".w64",
    ".aac",
    ".m4a",
    ".mka",
    ".mp3",
    ".mp2",
    ".opus",
    ".ogg",
}


def active_review(db, job):
    return db.scalar(
        select(Task)
        .join(MovieJob, MovieJob.id == Task.job_id)
        .where(
            *source_peers(job), Task.type == "review_uploaded_audio", Task.status.in_(["QUEUED", "RUNNING"])
        )
    )


def pending_uploads(db, job):
    record = db.get(SourceTrackChoices, source_key(job))
    return bool(
        record
        and any(not e.get("task_id") and not e.get("removed") for e in record.data.get("audio_imports", []))
    )


def retry_allowed(db, job, task):
    allowed(db, job)
    while task.retry_of:
        task = db.get(Task, task.retry_of)
    record = db.get(SourceTrackChoices, source_key(job))
    if not record or not any(
        e.get("task_id") == task.id and not e.get("removed") for e in record.data.get("audio_imports", [])
    ):
        raise ValueError("The audio uploads for this batch have been removed")


def allowed(db, job, *, task_id=None):
    from backend.app.remux import remux_status

    if job.state not in TRACK_EDIT_STAGES and not remux_status(db, job, ignore_task_id=task_id)["available"]:
        raise ValueError("Upload audio during track review or when the video is ready for remux")
    if not track_analysis_complete(job.analysis):
        raise ValueError("Wait for source track analysis before uploading audio")
    busy = db.scalar(
        select(Task.id)
        .join(MovieJob, MovieJob.id == Task.job_id)
        .where(
            *source_peers(job),
            Task.lane == "tracks",
            Task.status.in_(["QUEUED", "RUNNING"]),
            Task.id != (task_id or ""),
        )
    )
    if busy:
        raise ValueError("Wait for the current source track review or subtitle search to finish")


def register_file(job_id, path, filename, upload_id):
    from backend.app.services import get_job

    try:
        with av.open(str(path), options={"protocol_whitelist": "file,pipe"}) as media:
            if len(media.streams) != 1 or media.streams[0].type != "audio":
                raise ValueError("Each file must contain exactly one audio track and no video or subtitles")
            if not any(packet.size for packet in media.demux()):
                raise ValueError("Audio file contains no readable packets")
    except av.FFmpegError as error:
        raise ValueError("The file could not be read as audio") from error
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with session() as db:
        queue.settings(db, lock=True)
        job = get_job(db, job_id, lock=True)
        allowed(db, job)
        key = source_key(job)
        record = db.get(SourceTrackChoices, key)
        if record is None:
            record = SourceTrackChoices(source_key=key, revision=0, data={})
            db.add(record)
        entries = record.data.get("audio_imports", [])
        duplicate = next((e for e in entries if e["sha256"] == digest and not e.get("removed")), None)
        if duplicate:
            path.unlink()
            path.parent.rmdir()
            return {"upload_id": duplicate["id"], "duplicate": True}
        if sum(not e.get("task_id") and not e.get("removed") for e in entries) >= 32:
            raise ValueError("Review or remove the pending audio uploads before adding more (32-file limit)")
        entry = {
            "id": upload_id,
            "filename": filename,
            "path": str(path.relative_to(get_settings().workspace_root)),
            "sha256": digest,
            "task_id": None,
        }
        record.data = {**record.data, "audio_imports": [*entries, entry]}
        record.updated_at = now()
        db.commit()
        return {"upload_id": upload_id, "duplicate": False}


async def receive_upload(request, job_id, filename):
    from backend.app.services import get_job

    if (
        not filename
        or len(filename) > 255
        or any(c in filename for c in ("/", "\\"))
        or any(ord(c) < 32 for c in filename)
    ):
        raise ValueError("Provide an audio filename without directory components")
    suffix = Path(filename).suffix.lower()
    if suffix not in EXTENSIONS:
        raise ValueError(
            "Choose a supported audio file, such as AC3, DTS, TrueHD, FLAC, WAV, AAC or a single-track MKA"
        )
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > MAX_UPLOAD_BYTES):
        raise HTTPException(413, "Audio file exceeds the 16 GB size limit")
    with session() as db:
        job = get_job(db, job_id)
        allowed(db, job)
        key = source_key(job)
    upload_id = str(uuid4())
    path = contained(get_settings().workspace_root, f"uploaded-audio/{key}/{upload_id}/original{suffix}")
    path.parent.mkdir(parents=True, exist_ok=True)
    retained = False
    try:
        size = 0
        with path.open("xb") as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Audio file exceeds the 16 GB size limit")
                await run_in_threadpool(output.write, chunk)
        if not size:
            raise ValueError("This audio file is empty")
        result = await run_in_threadpool(register_file, job_id, path, filename, upload_id)
        retained = True
        return result
    finally:
        if not retained:
            path.unlink(missing_ok=True)
            path.parent.rmdir()


def queue_review(db, job):
    from backend.app.services import enqueue, get_job

    queue.settings(db, lock=True)
    job = get_job(db, job.id, lock=True)
    allowed(db, job)
    record = db.get(SourceTrackChoices, source_key(job))
    pending = (
        [e for e in record.data.get("audio_imports", []) if not e.get("task_id") and not e.get("removed")]
        if record
        else []
    )
    if not pending:
        raise ValueError("No audio uploads are waiting for review")
    task = enqueue(db, job, stage=Stage.REVIEWING_AUDIO_UPLOAD)
    ids = {e["id"] for e in pending}
    used = [
        999_999,
        *(t["track_id"] for t in job.analysis.get("tracks", [])),
        *(t["track_id"] for t in record.data.get("uploads", [])),
        *(t["track_id"] for t in record.data.get("removed_uploads", [])),
        *(e["track_id"] for e in record.data.get("audio_imports", []) if e.get("track_id")),
    ]
    next_id = max(used)
    entries = []
    for entry in record.data["audio_imports"]:
        if entry["id"] in ids:
            next_id += 1
            entry = {**entry, "task_id": task.id, "track_id": next_id}
        entries.append(entry)
    record.data = {**record.data, "audio_imports": entries}
    db.commit()
    return {"task_id": task.id, "queued": True}


def imports_status(db, job):
    record = db.get(SourceTrackChoices, source_key(job))
    result = []
    for entry in record.data.get("audio_imports", []) if record else []:
        if entry.get("removed"):
            continue
        task = db.get(Task, entry["task_id"]) if entry.get("task_id") else None
        while task and (
            retry := db.scalar(select(Task).where(Task.retry_of == task.id).order_by(Task.created_at.desc()))
        ):
            task = retry
        result.append(
            {
                "id": entry["id"],
                "filename": entry["filename"],
                "track_id": entry.get("track_id"),
                "task_id": task.id if task else None,
                "status": task.status if task else "UPLOADED",
                "detail": task.progress_detail if task else {},
                "error": task.error_message if task else None,
            }
        )
    return result


def remove_upload(db, job, upload_id):
    from backend.app.subtitle_removal import removal_status, remove_added_track

    queue.settings(db, lock=True)
    record = db.get(SourceTrackChoices, source_key(job))
    entry = (
        next((e for e in record.data.get("audio_imports", []) if e["id"] == upload_id), None)
        if record
        else None
    )
    if not entry:
        raise LookupError("Audio upload not found")
    if entry.get("removed"):
        return
    status = removal_status(db, job)
    if not status["allowed"]:
        raise ValueError(status["reason"])
    if any(t["track_id"] == entry.get("track_id") for t in record.data.get("uploads", [])):
        remove_added_track(db, job.id, entry["track_id"], kind="audio", origins=("upload",), commit=False)
    record.data = {
        **record.data,
        "audio_imports": [
            {**e, "removed": True} if e["id"] == upload_id else e for e in record.data["audio_imports"]
        ],
    }
    db.commit()
