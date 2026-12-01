"""Durable background movie information and naming drafts; saved user details win."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, field_validator
from sqlalchemy import select

from backend.app.release_description import GenerateDescription
from backend.app.schemas import StrictModel
from shared.config import get_settings
from shared.models import Task
from shared.posters import separate_poster
from shared.release_naming import check_identity
from shared.state import Stage

router = APIRouter()


def request_naming(db, job, *, generated=None, retry=False):
    from backend.app.services import enqueue

    current = job.analysis.get("release_naming", {})
    description = generated["description"] if generated else current.get("description", "")
    if description:
        check_identity(description, job.imdb_id)
    if (
        generated is None
        and not description
        and (not job.imdb_id or not get_settings().ptgen_api_token.get_secret_value().strip())
    ):
        return None
    task = db.scalar(
        select(Task)
        .where(Task.job_id == job.id, Task.type == "name_release")
        .order_by(Task.created_at.desc(), Task.id.desc())
    )
    if task and task.status in {"QUEUED", "RUNNING"}:
        if generated and description != current.get("description", ""):
            raise ValueError("Wait for the current movie information and naming task to finish")
        return task
    if task and not retry and (generated is None or description == current.get("description")):
        return task  # Reopening a page never repeats an agent call or a failed fetch.
    job.analysis = {
        **job.analysis,
        "release_naming": {
            "request_id": str(uuid4()),
            **({"description": description} if description else {}),
            **(
                {
                    k: generated[k]
                    for k in ("provider", "source_url", "poster_url", "naming_warnings")
                    if k in generated
                }
                if generated
                else {}
            ),
        },
    }
    return enqueue(db, job, stage=Stage.NAMING_RELEASE)


def apply_draft(analysis):
    """Expose an editable draft without mutating an approved release snapshot."""
    draft = analysis.get("release_naming", {})
    details = dict(analysis.get("release_details") or {})
    if not details.get("movie_description", "").strip() and draft.get("description"):
        details["movie_description"] = draft["description"]
    if "poster_url" not in details and draft.get("poster_url"):
        details["poster_url"] = draft["poster_url"]
    details = separate_poster(details)
    result = draft.get("result", {})
    if (
        not details.get("chinese_name", "").strip()
        and result.get("chinese_name")
        and not result.get("needs_review")
    ):
        details["chinese_name"] = result["chinese_name"]
    return {**analysis, **({"release_details": details} if details else {})}


class PrepareNaming(StrictModel):
    description: str | None = Field(default=None, min_length=1, max_length=100000)

    @field_validator("description")
    @classmethod
    def printable_description(cls, value):
        if value is not None:
            if not value.strip() or any(ord(c) < 32 and c not in "\n\t" for c in value):
                raise ValueError("Provide a nonempty movie description without control characters")
            return value.strip()
        return value


@router.post("/jobs/{job_id}/release/naming", status_code=202)
def prepare(job_id: UUID, body: PrepareNaming):
    from backend.app import queue
    from backend.app.services import get_job, job_detail
    from shared.db import session

    with session() as db:
        queue.settings(db, lock=True)
        job = get_job(db, str(job_id), lock=True)
        generated = {"description": body.description} if body.description else None
        if request_naming(db, job, generated=generated, retry=True) is None:
            raise HTTPException(
                503, "Configure PT-Gen and an IMDb ID, or paste a movie description before naming."
            )
        db.commit()
        return job_detail(db, job)


@router.post("/jobs/{job_id}/release/description")
async def generate_for_job(job_id: UUID, body: GenerateDescription):
    from backend.app import queue
    from backend.app.release_description import generate_for_naming as generate
    from backend.app.services import get_job
    from shared.db import session

    # Check identity before contacting PT-Gen; network operations hold no database locks.
    with session() as db:
        get_job(db, str(job_id))
    generated = await generate(body)
    with session() as db:
        queue.settings(db, lock=True)
        job = get_job(db, str(job_id), lock=True)
        request_naming(db, job, generated=generated)
        db.commit()
    return generated
