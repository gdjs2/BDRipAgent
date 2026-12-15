"""Source-wide title intents reconcile through ordinary workers without interrupting them."""

from copy import deepcopy
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field, field_validator
from sqlalchemy import select

from backend.app import queue
from backend.app.schemas import ReleaseDetails, StrictModel
from backend.app.track_choices import choices_current, source_key, source_peers
from shared.config import get_settings, profiles
from shared.encoding import is_smoke_test
from shared.models import (
    Artifact,
    Event,
    MovieJob,
    Screenshot,
    SourceReleaseDetails,
    Task,
    TrackSelection,
    now,
)
from shared.naming import release_name
from shared.paths import contained, job_dir
from shared.state import Stage
from shared.system_settings import artifact_archives_enabled

router = APIRouter()

TITLE_EDIT_STAGES = {
    Stage.NEW,
    Stage.ANALYZING_SOURCE,
    Stage.RUNNING_CRF_ANALYSIS,
    Stage.WAITING_FOR_ENCODE_SELECTION,
    Stage.ENCODING,
    Stage.VALIDATING_ENCODE,
    Stage.WAITING_FOR_TRACK_SELECTION,
}
SAFE_RUNNING_TASKS = {"analyze", "crf_analysis", "encode", "validate"}
OUTPUT_TASKS = {
    "prepare_tracks",
    "mux",
    "generate_candidates",
    "select_screenshots",
    "render_screenshots",
    "generate_release",
    "sync_screenshots",
    "capture_screenshot",
    "index_screenshot_frames",
    "archive_artifacts",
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


def selected_title(job):
    return (job.analysis.get("title_change") or {}).get("title") or job.title


def project_title(job, value):
    """The UI shows the intent; workers and existing files retain their actual identity."""
    return {**value, "title": selected_title(job)}


def status(db, job):
    peers = list(db.scalars(select(MovieJob).where(*source_peers(job)).order_by(MovieJob.id)))
    desired = selected_title(job)
    intents = [peer.analysis.get("title_change") or {} for peer in peers]
    intents = [intent for intent in intents if intent.get("title") == desired]
    pending = any(intent.get("phase") in {"pending", "applying"} for intent in intents)
    errors = [intent["error"] for intent in intents if intent.get("error")]
    phase = next(
        (
            phase
            for phase in ["error", "applying", "pending", "applied"]
            if any(i.get("phase") == phase for i in intents)
        ),
        None,
    )
    available = len(title_options(job)) > 1
    return {
        "available": available,
        "reason": None if available else "This job has no alternative IMDb titles to choose from.",
        "selected_title": desired,
        "pending": pending,
        "phase": phase,
        "error": errors[0] if errors else None,
        "awaiting_release_confirmation": any(
            intent.get("awaiting_release_confirmation") for intent in intents
        ),
        "needs_sync": not pending
        and any(peer.title != desired or selected_title(peer) != desired for peer in peers),
        "variant_count": len(peers),
        "affected_variant_ids": [peer.id for peer in peers],
    }


def _name(job, title):
    name = release_name(
        title,
        job.year,
        profiles()[job.analysis_profile]["codec"],
        [track for track in job.analysis.get("prepared_tracks", []) if track["kind"] == "audio"],
        resolution_class="2160p" if job.analysis.get("workflow") == "uhd" else "1080p",
        dynamic_range=job.analysis.get("hdr_label"),
        rerip=job.rerip,
    )
    return ("SMOKE-TEST." if is_smoke_test(job) else "") + name


def _latest_request(db, job):
    # Immutable events recover an intent if an old worker merges a detached
    # analysis snapshot containing a previous title_change value.
    peer_ids = list(
        db.scalars(
            select(MovieJob.id).where(
                MovieJob.source_path == job.source_path,
                MovieJob.source_size == job.source_size,
                MovieJob.source_mtime_ns == job.source_mtime_ns,
            )
        )
    )
    row = db.scalar(
        select(Event)
        .where(Event.job_id.in_(peer_ids), Event.type == "title_change_requested")
        .order_by(Event.id.desc())
        .limit(1)
    )
    return deepcopy(row.data["request"]) if row else None


def _store(job, intent):
    job.analysis = {**job.analysis, "title_change": deepcopy(intent)}


def _notify(db, job, intent):
    from backend.app.services import event

    event(
        db,
        job.id,
        "title_updated",
        request_id=intent["id"],
        title=intent["title"],
        actual_title=job.title,
        release_name=job.release_name,
        phase=intent["phase"],
        error=intent.get("error"),
    )


def _finish(db, job, intent, phase, **extra):
    intent = {**intent, **extra, "phase": phase}
    if phase != "error":
        intent.pop("error", None)
    _store(job, intent)
    _notify(db, job, intent)
    return True


def _has_output(db, job):
    return bool(
        job.analysis.get("final_path")
        or job.analysis.get("remux_revision")
        or db.scalar(
            select(Artifact.id).where(
                Artifact.job_id == job.id,
                Artifact.artifact_type.in_(["FINAL_MKV", "SMOKE_TEST_MKV"]),
            )
        )
    )


def _active_tasks(db, job):
    return list(
        db.scalars(
            select(Task).where(
                Task.job_id == job.id,
                Task.lane.notin_(["quality", "metadata"]),
                Task.status.in_(["QUEUED", "RUNNING"]),
            )
        )
    )


def _preflight(db, job, *, requires_screenshots=False):
    settings = get_settings()
    if not (job.validation.get("valid") or job.validation.get("smoke_test")):
        raise ValueError("Title regeneration requires a validated retained video.")
    source = contained(settings.source_root, job.source_path, exists=True)
    stat = source.stat()
    if stat.st_size != job.source_size or str(stat.st_mtime_ns) != job.source_mtime_ns:
        raise ValueError("The original source changed; restore it before retrying the title change.")
    if not is_smoke_test(job):
        encoded = contained(
            job_dir(settings.workspace_root, job.id), job.analysis.get("encoded_path", ""), exists=True
        )
        if not encoded.is_file():
            raise ValueError("Restore the retained encoded video before retrying the title change.")
    if not db.scalar(select(TrackSelection.id).where(TrackSelection.job_id == job.id)):
        raise ValueError("Confirmed track choices are required before regenerating this title.")
    selected = list(
        db.scalars(select(Screenshot).where(Screenshot.job_id == job.id, Screenshot.selected.is_(True)))
    )
    expected = job.analysis.get("screenshot_selection", {}).get("count", job.screenshot_policy["count"])
    if (requires_screenshots or selected or job.analysis.get("screenshot_selection")) and len(
        selected
    ) != expected:
        raise ValueError("Restore the retained selected screenshot frames before retrying the title change.")


def _approved_details(db, job, intent, result):
    candidate = result.get("details")
    if not candidate and intent.get("release_details_approved"):
        candidate = intent.get("release_details")
    if candidate:
        return ReleaseDetails.model_validate(candidate).model_dump()
    # A historical task proves that generation was requested, but its current
    # job snapshot may now be a newer, unapproved draft. Verify exact approval.
    record = db.get(SourceReleaseDetails, source_key(job))
    current = job.analysis.get("release_details")
    if record and current and record.data.get("approved_revision") == record.revision:
        current = ReleaseDetails.model_validate(current).model_dump()
        if current == record.data.get("details"):
            return current
    return None


def _regenerate(db, job, intent, tasks):
    from backend.app.remux import queue_remux
    from backend.app.services import event

    # Validate every retained input before changing actual identity or touching
    # queued tasks. A missing input leaves current outputs fully usable.
    previous_analysis = deepcopy(job.analysis)
    result = previous_analysis.get("release_result") or {}
    previous_release = (
        bool(result)
        or intent.get("requires_release", False)
        or job.state == Stage.GENERATING_RELEASE
        or bool(db.scalar(select(Task.id).where(Task.job_id == job.id, Task.type == "generate_release")))
    )
    _preflight(db, job, requires_screenshots=previous_release)
    name = _name(job, intent["title"])
    details = _approved_details(db, job, intent, result) if previous_release else None
    intent = {
        key: value
        for key, value in intent.items()
        if key not in {"release_details", "release_details_approved"}
    }
    for task in tasks:
        if task.status == "QUEUED" and task.type in OUTPUT_TASKS:
            task.status, task.cancel_requested, task.finished_at = "CANCELLED", True, now()
            event(db, job.id, "task_cancelled", task_id=task.id, reason="Superseded by movie title selection")
    db.flush()  # Free the queued pipeline slot before queue_remux enqueues preparation.
    queue_remux(db, job, previous_analysis, automatic=True)
    job.title, job.release_name = intent["title"], name
    first = db.scalar(
        select(Task).where(Task.job_id == job.id, Task.type == "prepare_tracks", Task.status == "QUEUED")
    )
    return _finish(
        db,
        job,
        intent,
        "applying",
        applied_at=now().isoformat(),
        first_task_id=first.id,
        started_at=first.created_at.isoformat(),
        remux_revision_id=job.analysis["remux_revision"]["id"],
        requires_release=previous_release,
        awaiting_release_confirmation=previous_release and details is None,
        **({"release_details": details, "release_details_approved": True} if details is not None else {}),
    )


def _settle(db, job, intent):
    from backend.app.services import enqueue, event

    failure_types = OUTPUT_TASKS if artifact_archives_enabled(db) else OUTPUT_TASKS - {"archive_artifacts"}
    failed = db.scalar(
        select(Task)
        .where(
            Task.job_id == job.id,
            Task.type.in_(failure_types),
            Task.created_at >= datetime.fromisoformat(intent["started_at"]),
            Task.status.in_(["FAILED", "CANCELLED"]),
        )
        .order_by(Task.created_at.desc(), Task.id.desc())
    )
    if failed:
        return _finish(
            db,
            job,
            intent,
            "error",
            error=failed.error_message
            or "Title regeneration stopped. Retry the title selection to continue.",
            failed_task_id=failed.id,
        )
    if _active_tasks(db, job):
        return False
    if job.state == Stage.WAITING_FOR_RELEASE_DETAILS and intent.get("requires_release"):
        if intent.get("awaiting_release_confirmation"):
            return False
        # Ordinary workers automatically reuse a currently approved shared
        # revision. Legacy jobs can still have a valid previously approved
        # snapshot without that source record; reuse only that saved snapshot.
        details = ReleaseDetails.model_validate(intent["release_details"]).model_dump()
        job.analysis = {**job.analysis, "release_details": details}
        job.state, job.completed_at = Stage.GENERATING_RELEASE.value, None
        enqueue(db, job)
        event(db, job.id, "state_changed", state=job.state)
        return True
    if job.state == Stage.COMPLETE or (
        job.state == Stage.WAITING_FOR_RELEASE_DETAILS and not intent.get("requires_release")
    ):
        if job.state == Stage.COMPLETE and artifact_archives_enabled(db):
            result = job.analysis.get("release_result") or {}
            archive = result.get("archive_path", "")
            bundle = result.get("bundle_path")
            if not bundle or not archive or archive.split("/", 1)[0] != bundle:
                return False  # Existing workers dispatch the opt-in ZIP normally.
            if not any(
                item.get("kind") == "RELEASE_ARCHIVE" and item.get("path") == archive
                for item in result.get("artifacts", [])
            ):
                return False
        return _finish(
            db, job, intent, "applied", completed_at=now().isoformat(), awaiting_release_confirmation=False
        )
    return False


def _attempt(db, job):
    intent = deepcopy(job.analysis["title_change"])
    if intent["phase"] in {"applied", "error"}:
        return False
    try:
        if intent["phase"] == "applying":
            return _settle(db, job, intent)
        if job.title == intent["title"] and not intent.get("needs_regeneration"):
            return _finish(db, job, intent, "applied", completed_at=now().isoformat())
        tasks = _active_tasks(db, job)
        early = job.state in TITLE_EDIT_STAGES and not _has_output(db, job)
        running = [task for task in tasks if task.status == "RUNNING"]
        if early and all(task.type in SAFE_RUNNING_TASKS for task in running):
            job.title, job.release_name = intent["title"], _name(job, intent["title"])
            return _finish(db, job, intent, "applied", applied_at=now().isoformat())
        # Running work always finishes with its original title and snapshots.
        # Queued encodes/reviews are also retained and must finish normally.
        if running or any(task.type not in OUTPUT_TASKS for task in tasks):
            return False
        if job.state in TITLE_EDIT_STAGES and job.state != Stage.WAITING_FOR_TRACK_SELECTION:
            return False  # A re-encode or its validation still needs to finish.
        if job.state == Stage.WAITING_FOR_TRACK_SELECTION and not choices_current(db, job):
            return False  # Naming must not bypass pending review or track confirmation.
        return _regenerate(db, job, intent, tasks)
    except (ValueError, OSError, KeyError) as error:
        return _finish(db, job, intent, "error", error=str(error))


def _new_intent(job, request):
    previous = job.analysis.get("title_change") or {}
    return {
        **deepcopy(request),
        "phase": "pending",
        "previous_title": job.title,
        "needs_regeneration": previous.get("phase") in {"applying", "error"}
        and bool(previous.get("applied_at")),
        **(
            {
                "requires_release": True,
                "release_details": deepcopy(previous["release_details"]),
                "release_details_approved": True,
            }
            if previous.get("requires_release") and previous.get("release_details_approved")
            else {}
        ),
    }


def inherit_title(db, job):
    """Caller holds the queue mutex while creating a new variant of this source."""
    request = _latest_request(db, job)
    if not request:
        return False
    job.title, job.release_name = request["title"], _name(job, request["title"])
    _store(job, {**request, "phase": "applied", "applied_at": now().isoformat()})
    # The request remains durable if all its original variants are later deleted.
    db.add(Event(job_id=job.id, type="title_change_requested", data={"request": request, "inherited": True}))
    return True


def _pending_candidates(db):
    # Read current jobs, then use the Event.job_id index for each source. This
    # avoids repeatedly scanning the potentially large agent-output event log.
    candidates = list(
        db.scalars(
            select(MovieJob).where(MovieJob.deleted_at.is_(None)).execution_options(populate_existing=True)
        )
    )
    requests, pending = {}, []
    for job in candidates:
        key = source_key(job)
        if key not in requests:
            requests[key] = _latest_request(db, job)
        request = requests[key]
        current = job.analysis.get("title_change") or {}
        if request and (
            current.get("id") != request["id"]
            or current.get("phase") in {"pending", "applying"}
            or (current.get("phase") == "applied" and job.title != request["title"])
        ):
            pending.append(job.id)
    return requests, pending


def reconcile_pending_titles(db):
    """Narrow API-owned maintenance; no lease recovery, worker restart or commits."""
    requests, pending = _pending_candidates(db)
    if not pending:
        return []  # No queue writes or locks on an unused or already settled API.
    queue.settings(db, lock=True)
    # A selection may have committed while waiting for admission. Refresh its
    # event revision only after taking the same queue mutex as request writers.
    requests, pending = _pending_candidates(db)
    changed = []
    for job in db.scalars(
        select(MovieJob)
        .where(MovieJob.id.in_(pending), MovieJob.deleted_at.is_(None))
        .order_by(MovieJob.id)
        .execution_options(populate_existing=True)
        .with_for_update(key_share=True, skip_locked=True)
    ):
        request = requests[source_key(job)]
        current = job.analysis.get("title_change") or {}
        if current.get("id") != request["id"] or (
            current.get("phase") == "applied" and job.title != request["title"]
        ):
            _store(job, _new_intent(job, request))
            _notify(db, job, job.analysis["title_change"])
            changed.append(job)
        if _attempt(db, job) and job not in changed:
            changed.append(job)
    return changed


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
    from backend.app.services import get_job, job_detail, manifest
    from shared.db import session

    with session() as db:
        queue.settings(db, lock=True)
        anchor = get_job(db, str(job_id))
        if len(title_options(anchor)) < 2:
            raise ValueError("This job has no alternative IMDb titles to choose from.")
        if body.title not in title_options(anchor):
            raise ValueError("Choose a title from this job's saved IMDb title options")
        peers = list(
            db.scalars(
                select(MovieJob)
                .where(*source_peers(anchor))
                .order_by(MovieJob.id)
                .execution_options(populate_existing=True)
                .with_for_update(key_share=True)
            )
        )
        if all(
            selected_title(peer) == body.title
            and (peer.analysis.get("title_change") or {}).get("phase") != "error"
            and (
                peer.title == body.title
                or (peer.analysis.get("title_change") or {}).get("phase") in {"pending", "applying"}
            )
            for peer in peers
        ):
            return job_detail(db, anchor)
        request = {
            "id": str(uuid4()),
            "title": body.title,
            "requested_at": now().isoformat(),
            "source_job_id": anchor.id,
        }
        for peer in peers:
            _store(peer, _new_intent(peer, request))
            db.add(Event(job_id=peer.id, type="title_change_requested", data={"request": deepcopy(request)}))
        db.flush()
        for peer in peers:
            _notify(db, peer, peer.analysis["title_change"])
            _attempt(db, peer)
        db.commit()
        for peer in peers:
            manifest(db, peer)
        return job_detail(db, anchor)
