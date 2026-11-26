"""Quality measurements run independently against the current validated encode."""

from sqlalchemy import select

from shared.models import Task
from shared.state import Stage


def eligible(job):
    return bool(
        job.validation.get("valid")
        and job.analysis.get("encoded_path")
        and not job.analysis.get("encoding_skipped")
        and job.state != Stage.ENCODING
    )


def latest_task(db, job):
    encode = db.scalar(
        select(Task)
        .where(Task.job_id == job.id, Task.type == "encode")
        .order_by(Task.created_at.desc(), Task.id.desc())
    )
    query = select(Task).where(Task.job_id == job.id, Task.type == "measure_quality")
    if encode:
        query = query.where(Task.created_at >= encode.created_at)
    return db.scalar(query.order_by(Task.created_at.desc(), Task.id.desc()))


def request(db, job):
    from backend.app.services import enqueue

    if not eligible(job):
        raise ValueError("Quality measurement requires a completed, validated encode")
    previous = latest_task(db, job)
    if previous and previous.status in ("QUEUED", "RUNNING", "SUCCEEDED"):
        return previous
    return enqueue(db, job, stage=Stage.MEASURING_QUALITY, retry_of=previous)


def status(db, job):
    from backend.app.services import serialize

    task = latest_task(db, job)
    result = job.analysis.get("video_quality")
    if result and result.get("encoded_path") != job.analysis.get("encoded_path"):
        result = None
    return {"available": eligible(job), "task": serialize(task) if task else None, "result": result}
