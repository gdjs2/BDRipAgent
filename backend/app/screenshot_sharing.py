"""Refresh sibling screenshot galleries after their source pool grows."""

import json

from sqlalchemy import select

from backend.app.services import enqueue
from backend.app.track_choices import source_key
from shared.config import get_settings
from shared.models import MovieJob, Task
from shared.state import SCREENSHOT_SYNC_STATES, Stage


def ensure_shared_screenshots(db):
    root = get_settings().cache_root / "screenshots"
    for job in db.scalars(
        select(MovieJob)
        .where(MovieJob.deleted_at.is_(None), MovieJob.state.in_(SCREENSHOT_SYNC_STATES))
        .with_for_update(key_share=True, skip_locked=True)
    ):
        if not job.analysis.get("candidate_index"):
            continue  # The initial sampling stage imports the complete shared pool later.
        if db.scalar(
            select(Task.id).where(
                Task.job_id == job.id, Task.lane.notin_(["quality", "metadata"]), Task.status.in_(["QUEUED", "RUNNING"])
            )
        ):
            continue
        path = root / source_key(job) / "pool.json"
        if not path.exists():
            continue
        revision = json.loads(path.read_text())["revision"]
        if revision <= job.analysis.get("screenshot_shared_revision", 0):
            continue
        latest = db.scalar(
            select(Task)
            .where(Task.job_id == job.id, Task.type == "sync_screenshots")
            .order_by(Task.created_at.desc())
            .limit(1)
        )
        if latest and latest.status in ("FAILED", "CANCELLED"):
            continue  # Keep failure visible and allow explicit retry; never loop on a broken output.
        enqueue(db, job, stage=Stage.SYNCING_SCREENSHOTS)


def apply_shared_best(db, job):
    """Map source frame identities to each encode's independently verified candidates."""
    from shared.models import Screenshot, SourceScreenshotChoices
    from shared.screenshot_rules import is_b_frame_pair

    record = db.get(SourceScreenshotChoices, source_key(job))
    if not record:
        return
    ranks = {frame: rank for rank, frame in enumerate(record.data["frames"], 1)}
    db.flush()
    for row in db.scalars(select(Screenshot).where(Screenshot.job_id == job.id)):
        rank = ranks.get(row.info.get("source_frame_number")) if is_b_frame_pair(row.info) else None
        if rank:
            row.shortlisted = True
        if row.info.get("recommendation_rank") != rank:
            row.info = {**row.info, "recommendation_rank": rank}


def best_status(db, job):
    from shared.models import Screenshot, SourceScreenshotChoices
    from shared.screenshot_rules import is_b_frame_pair

    record = db.get(SourceScreenshotChoices, source_key(job))
    if not record:
        return {"revision": 0, "total": 0, "unavailable": 0}
    available = {
        row.info.get("source_frame_number")
        for row in db.scalars(select(Screenshot).where(Screenshot.job_id == job.id))
        if is_b_frame_pair(row.info)
    }
    frames = record.data["frames"]
    return {"revision": record.revision, "total": len(frames), "unavailable": len(set(frames) - available)}


def store_shared_best(db, job, candidate_ids, revision=None):
    """Caller holds the queue mutex. Preserve choices absent from this encode's gallery."""
    from backend.app.services import event
    from backend.app.track_choices import source_peers
    from shared.models import Screenshot, SourceScreenshotChoices, now
    from shared.screenshot_rules import is_b_frame_pair

    record = db.get(SourceScreenshotChoices, source_key(job))
    current_revision = record.revision if record else 0
    if revision is not None and revision != current_revision:
        raise ValueError("Best screenshots changed in another encoding. Refresh the gallery and try again.")
    rows = list(db.scalars(select(Screenshot).where(Screenshot.job_id == job.id)))
    choices = {row.candidate_id: row for row in rows}
    for candidate_id in candidate_ids:
        row = choices.get(candidate_id)
        if not row or not row.shortlisted or not is_b_frame_pair(row.info):
            raise ValueError("Add verified B-frame screenshots from this job's shortlist")
    peers = list(
        db.scalars(
            select(MovieJob).where(*source_peers(job)).order_by(MovieJob.id).with_for_update(key_share=True)
        )
    )
    frames = record.data["frames"] if record else []
    visible = {row.info.get("source_frame_number") for row in rows if is_b_frame_pair(row.info)}
    requested = [choices[c].info["source_frame_number"] for c in candidate_ids]
    frames = list(dict.fromkeys([f for f in frames if f not in visible] + requested))
    if len(frames) > 40:
        raise ValueError("The shared Best list supports at most 40 source frames")
    if not record:
        record = SourceScreenshotChoices(source_key=source_key(job), revision=0, data={})
        db.add(record)
    record.revision += 1
    record.data = {"frames": frames, "source_job_id": job.id}
    record.updated_at = now()
    db.flush()
    for peer in peers:
        apply_shared_best(db, peer)
        event(db, peer.id, "screenshot_best_updated", source_job_id=job.id, shared_revision=record.revision)
    return record


def seed_existing_best(db):
    """Upgrade the most recent human curation per source; agent suggestions stay local."""
    from backend.app.track_choices import source_peers
    from shared.models import Event, Screenshot, SourceScreenshotChoices
    from shared.screenshot_rules import is_b_frame_pair

    known = set(db.scalars(select(SourceScreenshotChoices.source_key)))
    for entry, job in db.execute(
        select(Event, MovieJob)
        .join(MovieJob, Event.job_id == MovieJob.id)
        .where(Event.type == "screenshot_best_updated", MovieJob.deleted_at.is_(None))
        .order_by(Event.id.desc())
    ):
        key = source_key(job)
        if key in known:
            continue
        rows = {
            row.candidate_id: row
            for row in db.scalars(select(Screenshot).where(Screenshot.job_id == job.id))
        }
        frames = [
            row.info["source_frame_number"]
            for candidate_id in entry.data.get("candidate_ids", [])
            if (row := rows.get(candidate_id)) is not None and is_b_frame_pair(row.info)
        ]
        db.add(
            SourceScreenshotChoices(
                source_key=key,
                revision=1,
                data={"frames": list(dict.fromkeys(frames)), "source_job_id": job.id},
                updated_at=entry.created_at,
            )
        )
        db.flush()
        known.add(key)
        for peer in db.scalars(select(MovieJob).where(*source_peers(job)).order_by(MovieJob.id)):
            apply_shared_best(db, peer)
