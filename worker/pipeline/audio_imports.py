"""Review external audio with the same local evidence and agent as source tracks."""

import json
from copy import deepcopy

from backend.app.audio_uploads import allowed
from backend.app.services import event
from backend.app.track_choices import seed_existing_choices, source_key
from shared.db import session
from shared.models import SourceTrackChoices, Task, now
from shared.paths import contained
from worker.adapters.source_tracks import link_file
from worker.adapters.track_review import review_tracks


def inspect_audio(ctx, entry):
    original = contained(ctx.settings.workspace_root, entry["path"], exists=True)
    path = ctx.output("audio-imports", f"{entry['id']}.mka")
    ctx.progress(None, phase=f"Reading audio properties: {entry['filename']}")
    ctx.run(
        [
            ctx.settings.mkvmerge_bin,
            "-o",
            path,
            "--no-chapters",
            "--no-global-tags",
            "--no-track-tags",
            "--no-attachments",
            original,
        ],
        allowed=(0, 1),
    )
    mkv_output = ctx.output("metadata", f"{entry['id']}-mkv.json")
    mkv = json.loads(ctx.run([ctx.settings.mkvmerge_bin, "-J", path], output=mkv_output))
    probe_output = ctx.output("metadata", f"{entry['id']}-probe.json")
    probe = json.loads(
        ctx.run(
            [
                ctx.settings.ffprobe_bin,
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ],
            output=probe_output,
        )
    )
    if len(mkv.get("tracks", [])) != 1 or mkv["tracks"][0]["type"] != "audio" or len(probe["streams"]) != 1:
        raise ValueError("The upload must contain exactly one audio stream")
    track, stream = mkv["tracks"][0], probe["streams"][0]
    properties = track["properties"]
    media_output = ctx.output("metadata", f"{entry['id']}-mediainfo.json")
    media = json.loads(ctx.run([ctx.settings.mediainfo_bin, "--Output=JSON", path], output=media_output))
    details = next(
        (item for item in media.get("media", {}).get("track", []) if item.get("@type") == "Audio"), {}
    )
    duration = float(probe.get("format", {}).get("duration") or stream.get("duration") or 0)
    if duration <= 0:
        raise ValueError("The uploaded audio duration could not be determined")
    metadata = {
        "track_id": entry["track_id"],
        "kind": "audio",
        "origin": "upload",
        "upload_id": entry["id"],
        "original_filename": entry["filename"],
        "name": "",
        "source_audio_metadata": {
            "name": properties.get("track_name", ""),
            "language": properties.get("language_ietf", properties.get("language", "und")),
        },
        "language": properties.get("language_ietf", properties.get("language", "und")),
        "codec": track["codec"],
        "codec_id": properties["codec_id"],
        "commercial_name": details.get("Format_Commercial_IfAny", ""),
        "format": details.get("Format", ""),
        "format_profile": details.get("Format_Profile", ""),
        "format_features": details.get("Format_AdditionalFeatures", ""),
        "channels": stream.get("channels"),
        "channel_layout": stream.get("channel_layout"),
        "sample_rate": properties.get("audio_sampling_frequency"),
        "bit_depth": properties.get("audio_bits_per_sample"),
        "bitrate": stream.get("bit_rate"),
        "duration": duration,
        "extractable": True,
        "source_order": entry["track_id"],
        "sha256": entry["sha256"],
        "upload_validated": True,
        "source_track_path": ctx.artifact(path, "AUDIO_UPLOAD", info={"track_id": entry["track_id"]}),
        "start_time": ctx.job.analysis["video"].get("start_time", 0),
    }
    if abs(duration - float(ctx.job.analysis["video"]["duration"])) > 5:
        metadata["audio_upload_note"] = (
            "The audio duration differs from the video by more than five seconds. Check that it belongs to the same cut and is synchronized before selecting it."
        )
    return metadata, path


def review_uploaded_audio(ctx):
    with session() as db:
        task = db.get(Task, ctx.task_id)
        while task.retry_of:
            task = db.get(Task, task.retry_of)
        record = db.get(SourceTrackChoices, source_key(ctx.job))
        entries = (
            [
                deepcopy(e)
                for e in record.data.get("audio_imports", [])
                if e.get("task_id") == task.id and not e.get("removed")
            ]
            if record
            else []
        )
        previous = (
            [deepcopy(t) for t in record.data.get("uploads", []) if t.get("kind") == "audio"]
            if record
            else []
        )
    if not entries:
        raise ValueError("The original audio uploads are no longer available")
    new, paths = [], {}
    for entry in entries:
        ctx.check()
        track, path = inspect_audio(ctx, entry)
        new.append(track)
        paths[entry["track_id"]] = path
    native = [deepcopy(t) for t in ctx.job.analysis.get("tracks", []) if t["kind"] == "audio"]
    for track in previous:
        source = contained(ctx.settings.workspace_root, track["upload_path"], exists=True)
        path = ctx.output("audio-imports", f"previous-{track['track_id']}.mka")
        link_file(source, path)
        track["source_track_path"] = str(path.relative_to(ctx.workspace))
    result = {"video": ctx.job.analysis["video"], "tracks": [*native, *previous, *new]}
    reviewed = review_tracks(ctx, result)
    ids = {entry["track_id"] for entry in entries}
    uploaded = []
    for track in reviewed:
        if track["track_id"] not in ids:
            continue
        original = next(e for e in entries if e["track_id"] == track["track_id"])
        destination = contained(ctx.settings.workspace_root, original["path"]).with_name("reviewed.mka")
        link_file(paths[track["track_id"]], destination)
        uploaded.append({**track, "upload_path": str(destination.relative_to(ctx.settings.workspace_root))})

    def save(db, job):
        # execute holds queue -> job -> task locks and has checked the task lease.
        allowed(db, job, task_id=ctx.task_id)
        seed_existing_choices(db, job)
        record = db.get(SourceTrackChoices, source_key(job))
        existing = [t for t in record.data.get("uploads", []) if t["track_id"] not in ids]
        record.data = {
            **record.data,
            "uploads": [*existing, *uploaded],
            "discovery_version": record.data.get("discovery_version", 0) + 1,
        }
        record.updated_at = now()
        event(db, job.id, "audio_uploaded", track_ids=sorted(ids), task_id=ctx.task_id)

    return save
