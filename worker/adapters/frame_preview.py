"""Reuse validation's source decode and persist metadata for instant frame browsing."""

import json
from uuid import uuid4

import numpy as np

from shared.frame_preview_index import INDEX_VERSION, TOLERANCE, write_frame_preview_index
from shared.hdr import hdr_info
from shared.screenshot_frames import frame_source
from worker.adapters.hdr import FrameHDRStats
from worker.adapters.source_tracks import source_key, source_lock
from worker.pipeline.validation import file_stamp, timeline
from worker.progress import plan


def inspect_video(ctx, path, step, video, label):
    duration = video.get("duration", 0)
    step.progress(0 if duration else None, phase=label)

    def report(frames, seconds):
        fraction = seconds / duration if duration else None
        step.progress(
            100 * fraction if fraction is not None else None,
            phase=label,
            decoded_frames=frames,
            decoded_seconds=round(seconds, 2),
            duration_seconds=duration,
            indeterminate=fraction is None or fraction >= 1,
        )

    types, keyframes = [], []
    hdr_stats = FrameHDRStats() if hdr_info(video)["hdr"] else None
    points = timeline(
        path, ctx.check, on_progress=report, frame_types=types, keyframes=keyframes, hdr_stats=hdr_stats
    )
    step.done(label + " complete", decoded_frames=len(points))
    return (
        np.asarray(points),
        np.asarray(types, dtype=np.uint8),
        np.asarray(keyframes, dtype=np.int64),
        hdr_stats.result() if hdr_stats is not None else None,
    )


def source_inspection(ctx, step, *, pinned_source=None):
    source = ctx.source()
    root = ctx.settings.cache_root / "frame-inspection" / source_key(ctx)
    path = root / "source.npz"
    decode_path = pinned_source or source
    identity = json.dumps(file_stamp(decode_path.stat()))
    with source_lock(ctx, root, phase="Waiting for the shared source frame inspection"):
        if path.exists():
            try:
                with np.load(path, allow_pickle=False) as saved:
                    if int(saved["version"]) == INDEX_VERSION and str(saved["identity"]) == identity:
                        arrays = saved["pts"], saved["types"], saved["keyframes"]
                        hdr_stats = (
                            json.loads(str(saved["hdr_statistics"])) if "hdr_statistics" in saved else None
                        )
                        if (
                            hdr_info(ctx.job.analysis["video"])["hdr"]
                            and (hdr_stats or {}).get("schema_version") != 1
                        ):
                            raise ValueError("Rebuilding the source inspection with HDR frame metadata")
                        if len(arrays[0]) > 1 and arrays[0].shape == arrays[1].shape:
                            ctx.log("Reusing the verified source frame timestamps and picture types.")
                            step.done("Source frame inspection reused", decoded_frames=len(arrays[0]))
                            return (*arrays, hdr_stats)
            except (KeyError, ValueError, OSError):
                pass
        arrays = inspect_video(ctx, decode_path, step, ctx.job.analysis["video"], "Inspecting source frames")
        if json.dumps(file_stamp(source.stat())) != identity:
            raise ValueError("Source changed during frame inspection")
        temporary = path.with_name(f".{path.name}.{uuid4()}.tmp")
        try:
            with temporary.open("wb") as stream:
                np.savez_compressed(
                    stream,
                    version=INDEX_VERSION,
                    identity=identity,
                    pts=arrays[0],
                    types=arrays[1],
                    keyframes=arrays[2],
                    hdr_statistics=json.dumps(arrays[3]),
                )
            ctx.check()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        return arrays


def save_preview_index(ctx, source, encoded, original, output):
    path = ctx.output("encode", "frame-preview-index.npz")
    write_frame_preview_index(
        path, source, encoded, original[0], output[0], original[1], output[1], output[2]
    )
    ctx.check()
    return ctx.artifact(path, "FRAME_PREVIEW_INDEX")


def prepare_frame_index(ctx):
    """One-time migration for already validated jobs; does not alter their release or choices."""
    from worker.pipeline.stages import update_analysis

    source = frame_source(ctx.settings, ctx.job)
    if source.preview is not None:
        return None
    steps = plan(ctx, source=48, encoded=48, save=4)
    original = source_inspection(ctx, steps["source"])
    output = (
        original
        if source.source == source.encoded
        else inspect_video(
            ctx,
            source.encoded,
            steps["encoded"],
            ctx.job.analysis.get("encoded_video", ctx.job.analysis["video"]),
            "Indexing encoded frame types",
        )
    )
    if source.source == source.encoded:
        steps["encoded"].done("Source-only preview frame types ready")
    if (
        len(original[0]) != len(source.points)
        or len(output[0]) != len(source.points)
        or not np.allclose(original[0], source.points, atol=TOLERANCE, rtol=0)
        or abs(output[0][0] - source.encoded_first) > TOLERANCE
    ):
        raise ValueError("Frame index disagrees with encode validation; validate the video again")
    steps["save"].progress(None, phase="Saving frame types and B/B navigation index")
    if frame_source(ctx.settings, ctx.job).version != source.version:
        raise ValueError("The video changed while indexing; reopen the frame picker")
    relative = save_preview_index(ctx, source.source, source.encoded, (source.points, *original[1:]), output)
    return update_analysis({"frame_preview_index": relative})
