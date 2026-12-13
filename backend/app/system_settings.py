"""System options, serialized with task admission through the queue mutex."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import queue
from shared.config import profiles
from shared.db import get_db
from shared.models import MovieJob, SystemSettings, Task, now
from shared.profile_defaults import DEFAULT_PROFILES, validate_default_profile
from shared.system_settings import system_preferences

router = APIRouter(prefix="/system/settings")
DB = Annotated[Session, Depends(get_db)]


class UpdateSystemSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generate_artifact_archives: StrictBool = False
    default_rate_control: Literal["crf", "bitrate"] = "crf"
    encoding_bitrate_unit: Literal["Kbps", "Mbps"] = "Mbps"
    default_profile_x264_1080p: str = Field(default="x264-live", min_length=1, max_length=100)
    default_profile_x265_1080p: str = Field(default="x265-live", min_length=1, max_length=100)
    default_profile_x265_uhd: str = Field(default="x265-uhd", min_length=1, max_length=100)

    @model_validator(mode="after")
    def has_update(self):
        if not self.model_fields_set:
            raise ValueError("Specify a system setting to update")
        available = profiles()
        for category in DEFAULT_PROFILES:
            field = f"default_profile_{category}"
            if field in self.model_fields_set:
                validate_default_profile(category, getattr(self, field), available)
        return self


def cancel_artifact_archives(db):
    """Stop optional work without changing the release or deleting existing files."""
    from backend.app.services import event

    candidates = db.execute(
        select(Task.id, Task.job_id)
        .where(Task.type == "archive_artifacts", Task.status.in_(["QUEUED", "RUNNING"]))
        .order_by(Task.job_id, Task.id)
    ).all()
    for task_id, job_id in candidates:
        job = db.scalar(select(MovieJob).where(MovieJob.id == job_id).with_for_update())
        task = db.scalar(
            select(Task).where(Task.id == task_id).with_for_update().execution_options(populate_existing=True)
        )
        if task.status not in {"QUEUED", "RUNNING"} or task.cancel_requested:
            continue
        if task.status == "QUEUED":
            task.status, task.finished_at = "CANCELLED", now()
            task.error_message = "Artifact ZIP generation is disabled in System settings."
        else:
            task.cancel_requested = True
        if "artifact_archive_request" in job.analysis:
            job.analysis = {
                key: value for key, value in job.analysis.items() if key != "artifact_archive_request"
            }
        event(db, job_id, "task_cancel_requested", task_id=task.id, reason="artifact_archives_disabled")


@router.get("")
def read_settings(db: DB):
    return system_preferences(db)


@router.patch("")
def update_settings(body: UpdateSystemSettings, db: DB):
    queue.settings(db, lock=True)
    config = db.get(SystemSettings, 1)
    if config is None:
        config = SystemSettings(id=1)
        db.add(config)
    changes = body.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(config, field, value)
    if changes.get("generate_artifact_archives") is False:
        cancel_artifact_archives(db)
    db.commit()
    return read_settings(db)
