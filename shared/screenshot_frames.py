"""Timestamp-based frame matching shared by the preview and screenshot capture worker."""

import hashlib
import json
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import av
import numpy as np

from shared.encoding import is_smoke_test
from shared.frame_preview_index import (
    PICTURE_TYPES,
    TOLERANCE,
    FramePreviewIndex,
    file_identity,
    load_frame_preview_index,
)
from shared.paths import contained, job_dir


@dataclass
class FrameSource:
    source: Path
    encoded: Path
    points: np.ndarray
    source_first: float
    encoded_first: float
    crop: dict
    version: str
    preview: FramePreviewIndex | None = None
    display_video: dict | None = None

    @property
    def duration(self):
        return float(self.points[-1] - self.source_first + self.points[-1] - self.points[-2])

    def number_at(self, seconds):
        # The displayed frame holds until the next presentation timestamp.
        points = self.preview.encoded_pts if self.preview is not None else self.points
        first = float(points[0])
        return int(
            np.clip(
                np.searchsorted(points, seconds + first, side="right") - 1,
                0,
                len(self.points) - 1,
            )
        )

    def time_at(self, number):
        return float(self.points[number] - self.source_first)


@lru_cache(maxsize=8)
def _timestamps(signature):
    points = np.load(signature[0], allow_pickle=False)
    if points.ndim != 1 or len(points) < 2 or not np.isfinite(points).all() or np.any(np.diff(points) <= 0):
        raise ValueError("Invalid source frame timestamp index")
    points.flags.writeable = False
    return points


def frame_source(settings, job):
    if not (job.validation.get("valid") or job.validation.get("smoke_test")):
        raise ValueError("Finish encode validation before opening the frame picker")
    workspace = job_dir(settings.workspace_root, job.id)
    source = contained(settings.source_root, job.source_path, exists=True)
    stat = source.stat()
    if stat.st_size != job.source_size or str(stat.st_mtime_ns) != str(job.source_mtime_ns):
        raise ValueError("The source file changed; analyze the source again")
    index = job.analysis.get("source_frame_index")
    if not index:
        raise ValueError("Prepare the initial screenshot pool before opening the frame picker")
    index_path = contained(workspace, index, exists=True)
    points = _timestamps(file_identity(index_path))
    metrics = job.validation["metrics"]
    if metrics.get("source_frames") and len(points) != metrics["source_frames"]:
        raise ValueError("Source frame index disagrees with the validated frame count")
    first = float(metrics["source_first_pts"])
    if abs(points[0] - first) > TOLERANCE:
        raise ValueError("Source frame index disagrees with the validated first frame")
    encoded = (
        source if is_smoke_test(job) else contained(workspace, job.analysis["encoded_path"], exists=True)
    )
    encoded_first = first if is_smoke_test(job) else float(metrics["encoded_first_pts"])
    crop = job.analysis["crop"]
    identity = [
        [str(p), p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns]
        for p in (source, encoded, index_path)
    ]
    fingerprint = hashlib.sha256(json.dumps([identity, crop, first, encoded_first]).encode()).hexdigest()[:24]
    preview_path = job.analysis.get("frame_preview_index")
    preview = load_frame_preview_index(
        contained(workspace, preview_path) if preview_path else None, source, encoded
    )
    if preview is not None and (
        not np.array_equal(points, preview.source_pts)
        or abs(preview.encoded_pts[0] - encoded_first) > TOLERANCE
    ):
        preview = None
    return FrameSource(
        source,
        encoded,
        points,
        first,
        encoded_first,
        crop,
        fingerprint,
        preview,
        job.analysis.get("encoded_video", job.analysis.get("video")),
    )


def decode_window(path, start, end, *, deadline=None):
    """Decode only a short seek window, preserving original picture types and PTS."""
    deadline = deadline or time.monotonic() + 15
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 2
        container.seek(max(0, int((start - 0.1) / stream.time_base)), stream=stream, backward=True)
        for frame in container.decode(stream):
            if time.monotonic() > deadline:
                raise ValueError("Frame lookup took too long; try another position")
            if frame.pts is None:
                raise ValueError("Decoded frame is missing its presentation timestamp")
            pts = float(frame.pts * frame.time_base)
            if pts > end + TOLERANCE:
                break
            if pts >= start - TOLERANCE:
                yield pts, frame


def indexed_number(points, pts):
    position = int(np.searchsorted(points, pts))
    choices = [i for i in (position - 1, position) if 0 <= i < len(points)]
    nearest = min(choices, key=lambda i: abs(points[i] - pts))
    if abs(points[nearest] - pts) > TOLERANCE:
        return None
    return nearest


def pair_frames(source, first, last):
    if not 0 <= first <= last < len(source.points):
        raise ValueError("Frame number is outside the video")
    deadline = time.monotonic() + 20
    start, end = float(source.points[first]), float(source.points[last])
    original = {
        indexed_number(source.points, pts): frame
        for pts, frame in decode_window(source.source, start, end, deadline=deadline)
    }
    offset = source.encoded_first - source.source_first
    encoded = (
        original
        if source.encoded == source.source
        else {
            indexed_number(source.points, pts - offset): frame
            for pts, frame in decode_window(source.encoded, start + offset, end + offset, deadline=deadline)
        }
    )
    return {
        number: (original[number], encoded[number])
        for number in range(first, last + 1)
        if number in original and number in encoded
    }


def pair_info(source, number, frames):
    original, encoded = frames
    source_type = PICTURE_TYPES.get(int(original.pict_type), "Unknown")
    encoded_type = PICTURE_TYPES.get(int(encoded.pict_type), "Unknown")
    return {
        "frame_number": number,
        "time": source.time_at(number),
        "source_pts_seconds": float(source.points[number]),
        "source_type": source_type,
        "encoded_type": encoded_type,
        "eligible": source_type == encoded_type == "B",
    }


def pair_metadata(source, first, last):
    """Keep only frame metadata when browsing; decoded image buffers stay bounded."""
    if not 0 <= first <= last < len(source.points):
        raise ValueError("Frame number is outside the video")
    if source.preview is not None:
        return [
            source.preview.metadata(number)
            for number in range(first, last + 1)
            if source.preview.paired[number]
        ]
    deadline = time.monotonic() + 20
    start, end = float(source.points[first]), float(source.points[last])
    original = {
        indexed_number(source.points, pts): PICTURE_TYPES.get(int(frame.pict_type), "Unknown")
        for pts, frame in decode_window(source.source, start, end, deadline=deadline)
    }
    offset = source.encoded_first - source.source_first
    encoded = (
        original
        if source.encoded == source.source
        else {
            indexed_number(source.points, pts - offset): PICTURE_TYPES.get(int(frame.pict_type), "Unknown")
            for pts, frame in decode_window(source.encoded, start + offset, end + offset, deadline=deadline)
        }
    )
    return [
        {
            "frame_number": number,
            "time": source.time_at(number),
            "source_type": original[number],
            "encoded_type": encoded[number],
            "eligible": original[number] == encoded[number] == "B",
        }
        for number in range(first, last + 1)
        if number in original and number in encoded
    ]
