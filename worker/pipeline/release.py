"""Prepare selected outputs and run the pinned BDRip_Scripts release library."""

import asyncio
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.schemas import ReleaseSource
from shared.config import profiles
from shared.db import session
from shared.encoding import is_smoke_test
from shared.hdr import describe_hdr
from shared.models import Task
from shared.paths import artifact_root, contained, job_dir, write_json
from shared.posters import amazon_poster, release_poster, separate_poster, without_poster
from shared.release import selected_pairs
from worker.adapters.release_progress import ReleaseProgressReader
from worker.pipeline.artifact_archives import ARCHIVE_KIND
from worker.pipeline.release_exports import publish, release_paths, validate_name
from worker.progress import plan


def description_details(details, generated):
    """PT-Gen fills only the body; posters require an explicit saved selection."""
    return {**details, "movie_description": without_poster(generated["description"])}


def default_description(ctx, details):
    """Keep user text authoritative; resolve a missing description without DB locks."""
    draft = getattr(ctx.job, "analysis", {}).get("release_naming", {})
    if not details.get("movie_description", "").strip() and draft.get("description"):
        return description_details(details, draft), True, None
    if (
        details.get("movie_description", "").strip()
        or not ctx.job.imdb_id
        or not ctx.settings.ptgen_api_token.get_secret_value().strip()
    ):
        return details, False, None
    from backend.app.release_description import GenerateDescription
    from backend.app.release_description import generate_for_naming as generate

    ctx.progress(None, phase="Generating movie description")
    try:
        generated = asyncio.run(generate(GenerateDescription(url=ctx.job.imdb_id)))
    except (HTTPException, ValueError):
        return (
            details,
            False,
            (
                "PT-Gen could not generate the movie description. The built-in movie details and synopsis "
                "were used. You can edit the description and regenerate release files."
            ),
        )
    ctx.check()
    return description_details(details, generated), True, None


def generate(ctx):
    details = ctx.job.analysis["release_details"]
    # Validate again for saved jobs created before the source field was required.
    # A retry must fail before file generation or uploads if this field is absent.
    source = ReleaseSource(source=details.get("source", "")).source
    details = separate_poster({**details, "source": source})
    validate_name(ctx.job.release_name)
    ctx.source()
    details, auto_description, description_warning = default_description(ctx, details)
    if auto_description:
        from backend.app import queue
        from backend.app.release_naming import request_naming
        from backend.app.services import get_job

        with session() as db:
            queue.settings(db, lock=True)
            job = get_job(db, ctx.job.id, lock=True)
            # An existing background request already owns its description snapshot.
            if not job.analysis.get("release_naming"):
                request_naming(db, job, generated={"description": details["movie_description"]})
                db.commit()
    with session() as db:
        pairs = selected_pairs(db, ctx.job, ctx.settings)
        encode_task = db.scalar(
            select(Task)
            .where(Task.job_id == ctx.job.id, Task.type == "encode", Task.status == "SUCCEEDED")
            .order_by(Task.created_at.desc())
        )
    movie = contained(ctx.settings.completed_root, ctx.job.analysis["final_path"], exists=True)
    signature = []
    for pair in pairs:
        for kind in ("src", "encode"):
            path = Path(pair[kind])
            stat = path.stat()
            signature.append([str(path), stat.st_size, stat.st_mtime_ns])
    fingerprint = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    cache = contained(ctx.workspace, f"release-cache/{fingerprint}")
    package = contained(
        job_dir(ctx.settings.completed_root, ctx.job.id),
        f"releases/{ctx.task_id}/{ctx.job.release_name}",
    )
    output = ctx.output("release", "result.json")
    progress = output.with_name("progress.json")
    request = output.with_name("request.json")
    quality = ctx.job.analysis.get("video_quality")
    if quality and quality.get("encoded_path") != ctx.job.analysis.get("encoded_path"):
        quality = None
    metadata = getattr(ctx.job, "imdb_metadata", None) or {}
    default_poster = (
        amazon_poster(metadata.get("poster_url")) if metadata.get("imdb_id") == ctx.job.imdb_id else ""
    )
    write_json(
        request,
        {
            "details": details,
            "poster_url": release_poster(details.get("poster_url", "")) or default_poster,
            "title": ctx.job.title,
            "release_name": ctx.job.release_name,
            "year": ctx.job.year,
            "imdb_id": ctx.job.imdb_id,
            "smoke_test": is_smoke_test(ctx.job),
            "codec": profiles()[ctx.job.analysis_profile]["codec"],
            "workflow": ctx.job.analysis.get("workflow"),
            "validated_frames": ctx.job.validation.get("metrics", {}).get("encoded_frames"),
            "hdr_format": describe_hdr(ctx.job.analysis.get("encoded_video", {})),
            "video_quality": quality,
            "movie_path": str(movie),
            "package_dir": str(package),
            "pairs": pairs,
            "cache_dir": str(cache),
            "output_dir": str(output.parent),
            "metadata_cache": str(contained(ctx.workspace, "release-cache/movie-metadata.json")),
            "metadata_timeout": ctx.settings.imdb_timeout_seconds,
            "metadata_provider": f"imdbinfo {version('imdbinfo')}",
            "release_date_cache": str(
                contained(ctx.settings.cache_root, f"movie-release-dates/{ctx.job.imdb_id}.json")
            )
            if ctx.job.imdb_id
            else None,
            "remote_suffix": f"{ctx.job.id[:8]}-{fingerprint[:12]}",
            "encoder_log": str(contained(ctx.workspace, encode_task.log_path, exists=True))
            if encode_task
            else None,
        },
    )
    steps = plan(ctx, files=85, publication=15)
    steps["files"].progress(None, phase="Preparing release")
    steps["files"].run(
        [ctx.settings.bdrip_python, Path(__file__).parents[1] / "adapters/release_runner.py", request],
        progress_reader=ReleaseProgressReader(progress),
        env={"TU_TTG_TOKEN": ctx.settings.tu_ttg_token.get_secret_value()},
    )
    result = json.loads(output.read_text())
    if description_warning:
        result["warnings"] = [*result.get("warnings", []), description_warning]
    artifacts = []
    steps["files"].done("Release files generated and verified")
    steps["publication"].progress(None, phase="Preparing release ART directory")
    staging = {item["kind"]: item for item in result.pop("artifacts")}
    exported = publish(steps["publication"], list(staging.values()))
    for item in exported:
        # The bridge runs locally; paths still must belong to configured storage.
        relative = ctx.artifact(
            Path(item["path"]),
            item["kind"],
            storage=item["storage"],
            info={
                "smoke_test": is_smoke_test(ctx.job),
                **(
                    {
                        "staging": {
                            "storage": staging[item["kind"]]["storage"],
                            "path": str(
                                Path(staging[item["kind"]]["path"]).relative_to(
                                    artifact_root(ctx.settings, ctx.job.id, staging[item["kind"]]["storage"])
                                )
                            ),
                        }
                    }
                    if item["kind"] in staging
                    else {}
                ),
            },
        )
        artifacts.append({"path": relative, "kind": item["kind"], "storage": item["storage"]})
    result["artifacts"] = artifacts
    result.update(release_paths(exported, ctx.settings.artifacts_root))
    result["candidate_ids"] = [p["candidate_id"] for p in pairs]
    result["details"] = details
    result["auto_movie_description"] = auto_description
    result["task_id"] = ctx.task_id
    # The public result contains relative artifact paths, never upload credentials.
    write_json(output, result)
    ctx.artifact(output, "RELEASE_REPORT")

    def save(db, job):
        from worker.output_backups import retire_outputs
        from worker.pipeline.release_exports import KINDS

        job.analysis = {**job.analysis, "release_result": result}
        retire_outputs(
            db, job, kinds=KINDS | {ARCHIVE_KIND}, keep_paths={(a["storage"], a["path"]) for a in artifacts}
        )

    return save
