"""Silent playback and exact frame inspection before queuing a pool capture."""

import asyncio
import io
import math
from collections import OrderedDict
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import queue
from backend.app.media_preview import SEGMENT_SECONDS, connected
from backend.app.services import enqueue, get_job, serialize
from shared.config import get_settings
from shared.db import get_db, session
from shared.models import Screenshot, Task
from shared.screenshot_frames import (
    decode_window,
    frame_source,
    indexed_number,
    pair_frames,
    pair_info,
    pair_metadata,
)
from shared.state import SCREENSHOT_SYNC_STATES, Stage

router = APIRouter()
DB = Annotated[Session, Depends(get_db)]


class CaptureFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frame_number: int = Field(ge=0, strict=True)
    version: str = Field(min_length=24, max_length=24)


def snapshot(db, job_id, expected=None):
    job = get_job(db, str(job_id))
    if job.state not in SCREENSHOT_SYNC_STATES:
        raise HTTPException(409, "The frame picker is available while selecting screenshots or after release")
    source = frame_source(get_settings(), job)
    if expected and source.version != expected:
        raise HTTPException(409, "The video changed. Reopen the frame picker.")
    return job, source


class ScreenshotPreview:
    def __init__(self):
        self.slots = asyncio.Semaphore(2)
        self.cache = OrderedDict()
        self.pending = 0
        self.images = OrderedDict()
        self.image_size = 0
        self.inflight = {}
        self.workers = set()

    async def close(self):
        await asyncio.gather(*self.workers, return_exceptions=True)

    async def work(self, function, *args):
        if self.pending >= 6:
            raise HTTPException(429, "Frame preview is busy; try again shortly")
        self.pending += 1
        try:
            await self.slots.acquire()
        except BaseException:
            self.pending -= 1
            raise
        # Cancelling to_thread's awaiter does not stop its decoder thread. Keep
        # admission owned by the work until it actually finishes, even after the
        # HTTP request disconnects. Queued requests remain cancellable above.
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        self.workers.add(task)

        def finished(done):
            self.workers.discard(done)
            self.slots.release()
            self.pending -= 1
            if not done.cancelled():
                done.exception()  # Retrieve failures from disconnected requests.

        task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def window(self, source, at):
        bucket = int(max(0, at) // SEGMENT_SECONDS)
        key = (source.version, source.preview is not None, bucket)
        if key not in self.cache:
            first = max(0, source.number_at(bucket * SEGMENT_SECONDS) - 1)
            last = source.number_at(min(source.duration, (bucket + 1) * SEGMENT_SECONDS))
            self.cache[key] = (
                pair_metadata(source, first, last)
                if source.preview is not None
                else await self.work(pair_metadata, source, first, last)
            )
        self.cache.move_to_end(key)
        while len(self.cache) > 64:
            self.cache.popitem(last=False)
        return self.cache[key]

    @staticmethod
    def render_frames(source, first, last):
        """Only the encoded video needs decoding to display an indexed frame."""
        points = source.preview.encoded_pts
        images = {}
        for pts, frame in decode_window(source.encoded, float(points[first]), float(points[last])):
            number = indexed_number(points, pts)
            if number is None or not first <= number <= last:
                continue
            from shared.hdr import review_image

            image = review_image(frame, source.display_video or {})
            image.thumbnail((1280, 720))
            data = io.BytesIO()
            image.save(data, format="JPEG", quality=90)
            images[number] = data.getvalue()
        return images

    async def image(self, source, number):
        key = (source.version, number)
        if key not in self.images:
            first, last = source.preview.image_range(number)
            group = (source.version, first, last)
            if group not in self.inflight:
                task = asyncio.create_task(self.load_images(source, first, last, group))
                task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
                self.inflight[group] = task
            await asyncio.shield(self.inflight[group])
        if key not in self.images:
            raise HTTPException(422, "This source frame has no matching encoded image")
        self.images.move_to_end(key)
        return self.images[key]

    async def load_images(self, source, first, last, group):
        try:
            images = await self.work(self.render_frames, source, first, last)
            for number, value in images.items():
                key = (source.version, number)
                if key in self.images:
                    self.image_size -= len(self.images.pop(key))
                self.images[key] = value
                self.image_size += len(value)
            while self.image_size > 32 * 1024 * 1024 or len(self.images) > 240:
                _, old = self.images.popitem(last=False)
                self.image_size -= len(old)
        finally:
            self.inflight.pop(group, None)

    async def inspect(self, source, number, direction):
        if not 0 <= number < len(source.points):
            raise HTTPException(422, "Frame number is outside the video")
        if source.preview is not None:
            if direction:
                adjacent = source.preview.adjacent(number, direction)
                if adjacent is None:
                    raise HTTPException(404, "No more B/B frames in this direction")
                number = adjacent
            if not source.preview.paired[number]:
                raise HTTPException(422, "This source frame has no matching encoded frame")
            return source.preview.metadata(number), await self.image(source, number)
        if direction:
            # Search exact adjacent presentation frames; never snap to a distant scene.
            choices = []
            for span in (0.5, 2, 10):
                limit = source.number_at(source.time_at(number) + direction * span)
                first, last = sorted((number, limit))
                rows = await self.work(pair_metadata, source, first, last)
                choices = [r for r in rows if r["eligible"] and (r["frame_number"] - number) * direction > 0]
                if choices:
                    break
            if not choices:
                raise HTTPException(
                    404, "No B/B frame within ten seconds in this direction. Seek to another scene."
                )
            number = min(choices, key=lambda r: abs(r["frame_number"] - number))["frame_number"]
        pairs = await self.work(pair_frames, source, number, number)
        if number not in pairs:
            raise HTTPException(422, "This source frame has no matching encoded frame")
        info = pair_info(source, number, pairs[number])
        # The still image shows the exact encoded frame, not a frame from the preview transcode.
        from shared.hdr import review_image

        image = review_image(pairs[number][1], source.display_video or {})
        image.thumbnail((1280, 720))
        data = io.BytesIO()
        image.save(data, format="JPEG", quality=90)
        return info, data.getvalue()


@router.get("/jobs/{job_id}/screenshots/preview")
async def info(job_id: UUID, request: Request, db: DB):
    job, source = snapshot(db, job_id)
    db.close()
    media = await connected(request, request.app.state.media_preview.info(source.encoded))
    video = next(t["index"] for t in media["tracks"] if t["kind"] == "video")
    return {
        "indexed": source.preview is not None,
        "version": source.version,
        "duration": source.duration,
        "display_transform": media.get("display_transform"),
        "frames": len(source.points),
        "video": video,
        "playback": f"/api/jobs/{job_id}/screenshots/preview/playback/index.m3u8?v={source.version}&video={video}",
    }


@router.post("/jobs/{job_id}/screenshots/preview/prepare")
def prepare(job_id: UUID, db: DB):
    queue.settings(db, lock=True)
    job = get_job(db, str(job_id), lock=True)
    _, source = snapshot(db, job_id)
    if source.preview is not None:
        return {"indexed": True}
    task = enqueue(db, job, stage=Stage.INDEXING_SCREENSHOT_FRAMES)
    if task.type != "index_screenshot_frames":
        raise HTTPException(409, "Wait for the current screenshot task to finish before indexing")
    db.commit()
    return {"indexed": False, "task_id": task.id}


@router.get("/jobs/{job_id}/screenshots/preview/frames")
async def frames(job_id: UUID, request: Request, db: DB, v: str, at: float = Query(ge=0, le=86400)):
    _, source = snapshot(db, job_id, v)
    db.close()
    return await connected(request, request.app.state.screenshot_preview.window(source, at))


@router.get("/jobs/{job_id}/screenshots/preview/frame")
async def frame(
    job_id: UUID,
    request: Request,
    db: DB,
    v: str,
    frame_number: int | None = Query(default=None, ge=0),
    direction: int = Query(default=0, ge=-1, le=1),
    at: float = Query(default=0, ge=0, le=86400),
):
    _, source = snapshot(db, job_id, v)
    db.close()
    result, image = await connected(
        request,
        request.app.state.screenshot_preview.inspect(
            source, source.number_at(at) if frame_number is None else frame_number, direction
        ),
    )
    # Use the media service's bounded byte cache for exact-frame stills.
    request.app.state.media_preview.remember(
        ("screenshot-frame", source.version, result["frame_number"]), image
    )
    with session() as current:
        row = current.scalar(
            select(Screenshot).where(
                Screenshot.job_id == str(job_id),
                Screenshot.info["source_frame_number"].as_integer() == result["frame_number"],
            )
        )
        result["candidate_id"] = row.candidate_id if row else None
    return {
        **result,
        "image": f"/api/jobs/{job_id}/screenshots/preview/frame.jpg?v={v}&frame_number={result['frame_number']}",
    }


@router.get("/jobs/{job_id}/screenshots/preview/frame.jpg")
async def still(job_id: UUID, request: Request, db: DB, v: str, frame_number: int = Query(ge=0)):
    _, source = snapshot(db, job_id, v)
    db.close()
    service = request.app.state.media_preview
    key = ("screenshot-frame", source.version, frame_number)
    image = service.cached(key)
    if image is None:
        _, image = await connected(
            request, request.app.state.screenshot_preview.inspect(source, frame_number, 0)
        )
        service.remember(key, image)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.get("/jobs/{job_id}/screenshots/preview/playback/{part}")
async def playback(job_id: UUID, part: str, request: Request, db: DB, v: str, video: int = Query(ge=0)):
    _, source = snapshot(db, job_id, v)
    db.close()
    service = request.app.state.media_preview
    media = await connected(request, service.info(source.encoded))
    service.selection(media, video, -1, -1)
    if part == "index.m3u8":
        query = urlencode({"v": v, "video": video})
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            "#EXT-X-PLAYLIST-TYPE:VOD",
            "#EXT-X-TARGETDURATION:6",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-INDEPENDENT-SEGMENTS",
        ]
        for index in range(math.ceil(media["duration"] / SEGMENT_SECONDS)):
            length = min(SEGMENT_SECONDS, media["duration"] - index * SEGMENT_SECONDS)
            lines += [f"#EXTINF:{length:.6f},", f"{index}.ts?{query}"]
        return Response(
            "\n".join([*lines, "#EXT-X-ENDLIST", ""]),
            media_type="application/vnd.apple.mpegurl",
            headers={"Cache-Control": "private, no-store"},
        )
    if not part.endswith(".ts") or not part[:-3].isdigit() or len(part) > 12:
        raise HTTPException(404, "Unknown preview segment")
    data = await connected(
        request, service.segment(source.encoded, media, int(part[:-3]), video, -1, -1, native_rate=True)
    )
    return Response(data, media_type="video/mp2t", headers={"Cache-Control": "private, max-age=300"})


@router.post("/jobs/{job_id}/screenshots/capture", status_code=202)
async def capture(job_id: UUID, body: CaptureFrame, request: Request, db: DB):
    _, source = snapshot(db, job_id, body.version)
    db.close()
    if not 0 <= body.frame_number < len(source.points):
        raise HTTPException(422, "Frame number is outside the video")
    if source.preview is not None:
        inspected = source.preview.metadata(body.frame_number)
    else:
        inspected, _ = await connected(
            request, request.app.state.screenshot_preview.inspect(source, body.frame_number, 0)
        )
    if not inspected["eligible"]:
        raise HTTPException(409, "Choose a frame that is B in both the original and encoded video")
    with session() as current:
        queue.settings(current, lock=True)
        job = get_job(current, str(job_id), lock=True)
        snapshot(current, job_id, body.version)
        active = current.scalar(
            select(Task).where(
                Task.job_id == job.id, Task.lane.notin_(["quality", "metadata"]), Task.status.in_(["QUEUED", "RUNNING"])
            )
        )
        if active:
            raise HTTPException(409, "Wait for the current screenshot task to finish before adding a frame")
        job.analysis = {**job.analysis, "screenshot_capture": {**body.model_dump()}}
        task = enqueue(current, job, stage=Stage.ADDING_SCREENSHOT)
        current.commit()
        return serialize(task)
