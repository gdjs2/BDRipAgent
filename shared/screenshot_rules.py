"""Enforce time separation across encode variants of the same immutable source."""

import hashlib

from sqlalchemy import select, text

from shared.config import profiles
from shared.encoding import is_smoke_test
from shared.models import EncodeConfig, MovieJob, Screenshot


def is_b_frame_pair(candidate):
    return (
        candidate.get("b_frames_verified") is True
        and candidate.get("picture_type") == "B"
        and candidate.get("encoded_picture_type") == "B"
    )


def lock_source(db, job):
    if db.get_bind().dialect.name == "postgresql":
        identity = f"{job.source_path}\0{job.source_size}\0{job.source_mtime_ns}"
        key = int.from_bytes(hashlib.sha256(identity.encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def codec_for(db, job):
    config = db.scalar(select(EncodeConfig).where(EncodeConfig.job_id == job.id))
    return config.data["codec"] if config else profiles()[job.analysis_profile]["codec"]


def other_variant_frames(db, job):
    # Smoke variants reserve against each other, independently of real releases.
    codec = codec_for(db, job)
    rows = db.execute(
        select(MovieJob, Screenshot)
        .join(Screenshot, Screenshot.job_id == MovieJob.id)
        .where(
            MovieJob.id != job.id,
            MovieJob.deleted_at.is_(None),
            MovieJob.source_path == job.source_path,
            MovieJob.source_size == job.source_size,
            MovieJob.source_mtime_ns == job.source_mtime_ns,
            Screenshot.selected.is_(True),
        )
    ).all()
    return [
        {
            **shot.info,
            "job_id": peer.id,
            "codec": codec_for(db, peer),
            "spacing": max(
                job.screenshot_policy["min_spacing_seconds"], peer.screenshot_policy["min_spacing_seconds"]
            ),
        }
        for peer, shot in rows
        if is_smoke_test(peer) == is_smoke_test(job) and codec_for(db, peer) != codec
    ]


def reservation_for(candidate, reserved):
    return next(
        (
            r
            for r in reserved
            if candidate["source_frame_number"] == r["source_frame_number"]
            or abs(candidate["timeline_seconds"] - r["timeline_seconds"]) < r["spacing"]
        ),
        None,
    )


def conflicts(candidate, reserved):
    return reservation_for(candidate, reserved) is not None


def _frame_label(candidate):
    milliseconds = round(candidate["timeline_seconds"] * 1000)
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, fraction = divmod(remainder, 1000)
    timestamp = f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:03d}"
    label = f"frame {candidate.get('source_frame_number', 'unknown')}"
    candidate_id = candidate.get("candidate_id")
    details = f"candidate #{candidate_id}, {timestamp}" if candidate_id is not None else timestamp
    return f"{label} ({details})"


def _spacing_detail(first, second, minimum):
    gap = abs(first["timeline_seconds"] - second["timeline_seconds"])
    return f"{gap:.3f} seconds apart; minimum {minimum:g} seconds."


def check_other_variants(db, job, candidates):
    lock_source(db, job)
    reserved = other_variant_frames(db, job)
    for candidate in candidates:
        if match := reservation_for(candidate, reserved):
            if candidate["source_frame_number"] == match["source_frame_number"]:
                raise ValueError(
                    f"Selected {_frame_label(candidate)} is the same source frame as {match['codec']} "
                    f"selected {_frame_label(match)} in the other codec's selection."
                )
            raise ValueError(
                f"Selected {_frame_label(candidate)} is too close to {match['codec']} selected "
                f"{_frame_label(match)} in the other codec's selection: "
                + _spacing_detail(candidate, match, match["spacing"])
            )


def check_manual_spacing(candidates, policy, duration):
    ordered = sorted(candidates, key=lambda candidate: candidate["timeline_seconds"])
    for first, second in zip(ordered, ordered[1:]):
        if second["timeline_seconds"] - first["timeline_seconds"] < policy["min_spacing_seconds"]:
            raise ValueError(
                f"Selected {_frame_label(first)} is too close to selected {_frame_label(second)}: "
                + _spacing_detail(first, second, policy["min_spacing_seconds"])
            )
    points = [candidate["timeline_seconds"] for candidate in ordered]
    from collections import Counter

    if max(Counter(c["scene_id"] for c in candidates).values(), default=0) > policy["max_per_scene"]:
        raise ValueError("Replacement repeats a selected scene")
    if duration <= 0 or len({min(3, int(t / duration * 4)) for t in points}) < policy["min_timeline_bins"]:
        raise ValueError("Replacement loses the required timeline coverage")
