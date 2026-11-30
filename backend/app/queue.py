"""Database-owned queue: serialize admission, never hold a lock during media work."""

from datetime import UTC

from sqlalchemy import func, or_, select, update

from shared.config import get_settings
from shared.models import MovieJob, QueueSettings, Task, now
from shared.state import SCREENSHOT_SYNC_STATES, TRACK_TASK_STATES, Stage
from shared.system_settings import artifact_archives_enabled

RELEASE_LIMIT = 1


def settings(db, *, lock=False):
    # Migrations seed this row. Also support fresh databases created by tests.
    if db.get(QueueSettings, 1) is None:
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        db.execute(
            insert(QueueSettings)
            .values(id=1, max_encoding_tasks=1, max_crf_tasks=1, max_other_tasks=3, paused=False)
            .on_conflict_do_nothing()
        )
    if lock and db.get_bind().dialect.name == "sqlite":
        # SQLite has no SELECT FOR UPDATE; a write reserves this short transaction.
        db.execute(update(QueueSettings).where(QueueSettings.id == 1).values(id=1))
    query = select(QueueSettings).where(QueueSettings.id == 1).execution_options(populate_existing=True)
    return db.scalar(query.with_for_update() if lock else query)


def running_count(db):
    # Every live process still owns a worker, including paused encoders.
    return db.scalar(select(func.count()).select_from(Task).where(Task.status == "RUNNING"))


def pending(db, *, include_held=False):
    query = (
        select(Task)
        .join(MovieJob, MovieJob.id == Task.job_id)
        .where(
            Task.status == "QUEUED",
            MovieJob.deleted_at.is_(None),
            or_(
                (Task.lane == "pipeline") & (Task.stage == MovieJob.state),
                Task.lane == "metadata",
                (
                    (Task.lane == "quality")
                    & MovieJob.validation["valid"].as_boolean().is_(True)
                    & (MovieJob.state != "ENCODING")
                ),
                (Task.lane == "screenshots") & MovieJob.state.in_(SCREENSHOT_SYNC_STATES),
                (Task.lane == "artifacts") & (MovieJob.state == Stage.COMPLETE),
                *[
                    (Task.lane == "tracks") & (Task.stage == stage) & MovieJob.state.in_(states)
                    for stage, states in TRACK_TASK_STATES.items()
                ],
            ),
        )
        .order_by(Task.queue_priority.desc(), Task.created_at, Task.id)
    )
    if not include_held:
        query = query.where(Task.held.is_(False))
    tasks = db.scalars(query).all()
    # Keep other-task positions and saved order; CRF always leads final encodes
    # within their shared pool, even after a manual reorder.
    encoding = [t for t in tasks if task_pool(t) == "encoding"]
    encoding.sort(key=lambda t: t.type != "crf_analysis")
    ordered = iter(encoding)
    return [next(ordered) if task_pool(t) == "encoding" else t for t in tasks]


def task_pool(task):
    return "encoding" if task.type in {"encode", "crf_analysis"} else "other"


def limits(config):
    capacity = get_settings().worker_capacity
    return {
        "encoding": min(config.max_encoding_tasks, capacity),
        "other": min(config.max_other_tasks, capacity),
    }


def encoding_slot_taken(task):
    # A requested stop is not yet a free slot. A granted resume reserves its
    # slot before SIGCONT, even while paused_at still records the stopped process.
    return task.paused_at is None or not task.pause_requested


def encoding_order(task):
    ready = task.resume_requested_at if task.status == "RUNNING" else task.created_at
    started = task.started_at or task.created_at
    return (
        -task.queue_priority,
        ready.replace(tzinfo=UTC) if ready.tzinfo is None else ready,
        started.replace(tzinfo=UTC) if started.tzinfo is None else started,
        task.id,
    )


def rebalance_encodings(db, config):
    """Caller owns the queue lock; workers alone signal/acknowledge processes."""
    from backend.app.services import event

    running = db.scalars(
        select(Task)
        .where(Task.status == "RUNNING", Task.type == "encode")
        .order_by(Task.started_at.asc().nulls_first(), Task.created_at, Task.id)
        .with_for_update()
    ).all()
    limit = limits(config)["encoding"]
    all_running = db.scalars(select(Task).where(Task.status == "RUNNING")).all()
    crf_count = sum(t.type == "crf_analysis" for t in all_running)
    pending_crf = sum(t.type == "crf_analysis" for t in pending(db)) if not config.paused else 0
    # CRF may replace a confirmed stopped encoder at the global capacity ceiling.
    # It still needs an encoding slot, and never displaces other tasks.
    other_count = sum(task_pool(t) == "other" for t in all_running)
    reserved_crf = min(
        pending_crf,
        max(0, limit - crf_count),
        max(0, get_settings().worker_capacity - other_count - crf_count),
    )
    encode_limit = max(0, limit - crf_count - reserved_crf)
    cancelling = sum(t.cancel_requested and encoding_slot_taken(t) for t in running)
    granted = [t for t in running if not t.pause_requested and not t.cancel_requested]
    # Keep the earliest starts; repeated polls must not pause more work merely
    # because a previously requested SIGSTOP has not been acknowledged yet.
    for task in granted[max(0, encode_limit - cancelling) :]:
        task.pause_requested = True
        task.resume_requested_at = task.resume_requested_at or now()
        event(
            db, task.job_id, "task_pause_requested", task_id=task.id, paused=True,
            reason="crf_priority" if reserved_crf else "encoding_limit",
        )
    if config.paused:
        return  # Global queue pause blocks admissions, not existing active work.
    remaining = min(
        encode_limit - sum(encoding_slot_taken(task) for task in running),
        get_settings().worker_capacity
        - sum(t.type != "encode" or encoding_slot_taken(t) for t in all_running)
        - reserved_crf,
    )
    if remaining <= 0:
        return
    waiting = [
        task
        for task in running
        if task.pause_requested
        and task.paused_at is not None
        and task.resume_requested_at is not None
        and not task.cancel_requested
    ]
    candidates = [*waiting, *(task for task in pending(db) if task.type == "encode")]
    worker_slots = max(0, get_settings().worker_capacity - running_count(db))
    for task in sorted(candidates, key=encoding_order):
        if remaining <= 0:
            break
        if task.status == "QUEUED":
            if worker_slots <= 0:
                continue
            # Reserve its place in this admission calculation without claiming
            # the broker task. Later resumes cannot jump ahead of this encode.
            worker_slots -= 1
        else:
            task.pause_requested = False
            event(db, task.job_id, "task_resume_admitted", task_id=task.id)
        remaining -= 1


def available(db, config):
    if config.paused:
        return []
    running = db.scalars(select(Task).where(Task.status == "RUNNING")).all()
    remaining = limits(config)
    release_slots = RELEASE_LIMIT - sum(t.type == "generate_release" for t in running)
    archive_slots = 1 - sum(t.type == "archive_artifacts" for t in running)
    # Confirmed paused encodes release encoding capacity, but retain a worker.
    for task in running:
        if task.type != "encode" or encoding_slot_taken(task):
            remaining[task_pool(task)] -= 1
    slots = max(0, get_settings().worker_capacity - len(running))
    # Only CRF may borrow physical workers retained by stopped encodes.
    # All active work remains bounded by worker_capacity.
    active_slots = max(
        0, get_settings().worker_capacity - sum(
            t.type != "encode" or encoding_slot_taken(t) for t in running
        ),
    )
    result = []
    archives_enabled = artifact_archives_enabled(db)
    for task in pending(db):
        if not active_slots:
            break
        if not slots and task.type != "crf_analysis":
            continue
        pool = task_pool(task)
        if task.type == "generate_release" and release_slots <= 0:
            continue  # Serialize releases without holding up other kinds of work.
        if task.type == "archive_artifacts" and (not archives_enabled or archive_slots <= 0):
            continue
        if remaining[pool] <= 0:
            continue  # A full pool must not block ready work in another pool.
        remaining[pool] -= 1
        if task.type == "generate_release":
            release_slots -= 1
        if task.type == "archive_artifacts":
            archive_slots -= 1
        result.append(task)
        slots = max(0, slots - 1)
        active_slots -= 1
    return result


def snapshot(db):
    config = settings(db)
    jobs = {j.id: j for j in db.scalars(select(MovieJob).where(MovieJob.deleted_at.is_(None)))}

    def row(task):
        job = jobs[task.job_id]
        return {
            "id": task.id,
            "job_id": job.id,
            "title": job.title,
            "profile": job.analysis_profile,
            "smoke_test": job.analysis.get("smoke_test") is True,
            "type": task.type,
            "pool": task_pool(task),
            "lane": task.lane,
            "status": task.status,
            "held": task.held,
            "progress": task.progress,
            "cancel_requested": task.cancel_requested,
            "can_pause": task.can_pause,
            "pause_requested": task.pause_requested,
            "paused_at": task.paused_at,
            "resume_requested_at": task.resume_requested_at,
            "created_at": task.created_at,
        }

    running = db.scalars(select(Task).where(Task.status == "RUNNING").order_by(Task.started_at)).all()
    return {
        "max_encoding_tasks": config.max_encoding_tasks,
        "shared_encoding_queue": True,
        "max_crf_tasks": config.max_encoding_tasks,
        "max_other_tasks": config.max_other_tasks,
        "max_release_tasks": RELEASE_LIMIT,
        "running_release_tasks": sum(t.type == "generate_release" for t in running),
        "effective_encoding_limit": limits(config)["encoding"],
        "effective_crf_limit": limits(config)["encoding"],
        "effective_other_limit": limits(config)["other"],
        "running_encoding_tasks": sum(t.type == "encode" and encoding_slot_taken(t) for t in running),
        "paused_encoding_tasks": sum(t.type == "encode" and not encoding_slot_taken(t) for t in running),
        "running_crf_tasks": sum(t.type == "crf_analysis" for t in running),
        "running_other_tasks": sum(task_pool(t) == "other" for t in running),
        "capacity": get_settings().worker_capacity,
        "paused": config.paused,
        "running": [row(t) for t in running if t.job_id in jobs],
        "queued": [row(t) for t in pending(db, include_held=True)],
    }
