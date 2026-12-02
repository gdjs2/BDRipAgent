"""Select a saved IMDb title without interrupting any pipeline work."""

from uuid import UUID

from fastapi import APIRouter
from pydantic import Field, field_validator
from sqlalchemy import select

from backend.app import queue
from backend.app.schemas import StrictModel
from shared.config import profiles
from shared.encoding import is_smoke_test
from shared.models import Artifact, Task
from shared.naming import release_name
from shared.state import Stage

router = APIRouter()

# Existing workers retain a job snapshot while preparing tracks. Lock the title
# before that stage so their release-name save and the final mux use one identity.
TITLE_EDIT_STAGES = {
    Stage.NEW,
    Stage.ANALYZING_SOURCE,
    Stage.RUNNING_CRF_ANALYSIS,
    Stage.WAITING_FOR_ENCODE_SELECTION,
    Stage.ENCODING,
    Stage.VALIDATING_ENCODE,
    Stage.WAITING_FOR_TRACK_SELECTION,
}


def title_options(job):
    metadata = job.imdb_metadata or {}
    if not job.imdb_id or metadata.get("imdb_id") != job.imdb_id:
        return []
    options = metadata.get("title_options")
    if not isinstance(options, list):
        return []
    titles, seen = [], set()
    for option in options:
        title = option.get("title") if isinstance(option, dict) else None
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title) > 300
            or any(ord(c) < 32 for c in title)
            or title.casefold() in seen
        ):
            continue
        seen.add(title.casefold())
        titles.append(title)
    return titles


def status(db, job):
    if len(title_options(job)) < 2:
        return {"available": False, "reason": "This job has no alternative IMDb titles to choose from."}
    if job.state not in TITLE_EDIT_STAGES:
        return {
            "available": False,
            "reason": "Choose a title before track preparation starts; final mux naming is already in progress.",
        }
    # Re-encodes return to ENCODING while retaining their previous completed
    # output. Renaming only the database would leave those files inconsistent.
    if (
        job.analysis.get("final_path")
        or job.analysis.get("remux_revision")
        or db.scalar(
            select(Artifact.id).where(
                Artifact.job_id == job.id,
                Artifact.artifact_type.in_(["FINAL_MKV", "SMOKE_TEST_MKV"]),
            )
        )
    ):
        return {"available": False, "reason": "The title is locked because this job already has a final mux."}
    if db.scalar(
        select(Task.id).where(
            Task.job_id == job.id,
            Task.status == "RUNNING",
            Task.type.in_(["prepare_tracks", "mux", "generate_release"]),
        )
    ):
        return {"available": False, "reason": "Wait for final mux naming work to finish."}
    return {"available": True, "reason": None}


class SelectTitle(StrictModel):
    title: str = Field(min_length=1, max_length=300)

    @field_validator("title")
    @classmethod
    def printable_title(cls, value):
        if not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError("Choose a nonempty title without control characters")
        return value.strip()


@router.patch("/jobs/{job_id}/title")
def select_title(job_id: UUID, body: SelectTitle):
    from backend.app.services import event, get_job, job_detail, manifest
    from shared.db import session

    with session() as db:
        # Match worker admission/completion lock order. Either the edit commits
        # first, or preparation begins first and this request is rejected.
        queue.settings(db, lock=True)
        job = get_job(db, str(job_id), lock=True)
        available = status(db, job)
        if not available["available"]:
            raise ValueError(available["reason"])
        if body.title not in title_options(job):
            raise ValueError("Choose a title from this job's saved IMDb title options")
        if body.title == job.title:
            return job_detail(db, job)
        name = release_name(
            body.title,
            job.year,
            profiles()[job.analysis_profile]["codec"],
            [track for track in job.analysis.get("prepared_tracks", []) if track["kind"] == "audio"],
            resolution_class="2160p" if job.analysis.get("workflow") == "uhd" else "1080p",
            dynamic_range=job.analysis.get("hdr_label"),
        )
        previous_title = job.title
        job.title = body.title
        job.release_name = ("SMOKE-TEST." if is_smoke_test(job) else "") + name
        event(
            db,
            job.id,
            "title_updated",
            previous_title=previous_title,
            title=job.title,
            release_name=job.release_name,
        )
        db.commit()
        manifest(db, job)
        return job_detail(db, job)
