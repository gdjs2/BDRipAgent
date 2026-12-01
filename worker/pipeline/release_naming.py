"""Fetch PT-Gen once, then name the release in an independent, retryable task."""

import asyncio

from sqlalchemy import select

from backend.app.release_description import GenerateDescription
from backend.app.release_description import generate_for_naming as generate
from backend.app.services import get_job
from shared.agent_prompts import task_prompts
from shared.db import session
from shared.models import Task
from shared.paths import contained, job_dir, write_json
from shared.release_naming import ReleaseNamingResult, check_identity, validate_evidence
from worker.adapters.subtitles import review
from worker.runtime import Interrupted


def name_release(ctx):
    draft = dict(ctx.job.analysis["release_naming"])
    draft.pop("poster_url", None)
    request_id = draft["request_id"]
    if not draft.get("description"):
        ctx.progress(None, phase="Fetching PT-Gen movie information")
        generated = asyncio.run(generate(GenerateDescription(url=ctx.job.imdb_id)))
        check_identity(generated["description"], ctx.job.imdb_id)
        ctx.check()
        draft.update({key: value for key, value in generated.items() if key != "poster_url"})
        # A naming failure/restart reuses this extraction instead of fetching PT-Gen again.
        with session() as db:
            job = get_job(db, ctx.job.id, lock=True)
            task = db.scalar(select(Task).where(Task.id == ctx.task_id).with_for_update())
            if (
                not task
                or task.status != "RUNNING"
                or task.run_token != ctx.token
                or task.cancel_requested
                or job.analysis.get("release_naming", {}).get("request_id") != request_id
            ):
                raise Interrupted("Movie information request changed or task lease was lost")
            job.analysis = {**job.analysis, "release_naming": draft}
            db.commit()
    inventory = {
        "name": f"{ctx.job.title} ({ctx.job.year})",
        "imdb_id": ctx.job.imdb_id,
        "douban_description": draft["description"],
        "agent_prompt": task_prompts(ctx)["release_naming"],
    }
    check_identity(draft["description"], ctx.job.imdb_id)
    root = contained(job_dir(job_dir(ctx.settings.cache_root / "agent", ctx.job.id), ctx.task_id), "naming")
    write_json(root / "inventory.json", inventory)
    ctx.progress(None, phase="Generating Chinese release name")
    answer = review(ctx, naming=True, phase="Generating Chinese release name")
    result = ReleaseNamingResult.model_validate({k: v for k, v in answer.items() if k != "thread_id"})
    validate_evidence(result, inventory)
    report = {**result.model_dump(), "thread_id": answer.get("thread_id")}
    report["warnings"] = [*draft.get("naming_warnings", []), *report["warnings"]]
    path = ctx.output("release-naming", "result.json")
    write_json(path, report)
    relative = ctx.artifact(path, "RELEASE_NAMING")

    def save(db, job):
        current = job.analysis.get("release_naming", {})
        if current.get("request_id") != request_id:
            raise Interrupted("Movie information request changed while the agent was running")
        job.analysis = {
            **job.analysis,
            "release_naming": {**draft, "result": report, "report": relative, "task_id": ctx.task_id},
        }

    return save
