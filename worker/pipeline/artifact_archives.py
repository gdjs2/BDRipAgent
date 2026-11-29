"""Prepare reusable ZIP64 downloads of owned release directories before download."""

import hashlib
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from shared.models import MovieJob, Task
from shared.paths import contained
from shared.system_settings import artifact_archives_enabled

ARCHIVE_KIND = "RELEASE_ARCHIVE"


def build_archive(ctx, bundle_path):
    root = ctx.settings.artifacts_root
    relative = Path(bundle_path)
    if len(relative.parts) != 1 or " [ART] " not in relative.name:
        raise ValueError("Choose an owned release ART directory")
    original = root / relative
    if original.is_symlink():
        raise ValueError("Artifact directories must not be symlinks")
    bundle = contained(root, relative)
    owner = contained(root, f".owners/{ctx.job.id}.json", exists=True)
    record = json.loads(owner.read_text())
    if record.get("job_id") != ctx.job.id or bundle.name not in {
        record.get("bundle"),
        *record.get("bundles", []),
    }:
        raise ValueError("This release directory does not belong to the job")
    name = bundle.name.split(" [ART] ", 1)[1]
    if (bundle / (name + ".artifacts.zip")).is_symlink():
        raise ValueError("The archive destination must not be a symlink")
    archive = contained(bundle, name + ".artifacts.zip")
    files = []
    for path in sorted(bundle.rglob("*")):
        if path.name.startswith((".archive-", ".release-")) or path == archive:
            continue
        if path.is_symlink():
            raise ValueError("Artifact archives cannot contain symlinks")
        if path.is_file():
            contained(bundle, path.relative_to(bundle), exists=True)
            files.append(path)
    if not files:
        raise ValueError("The release directory is empty")

    def fingerprint(path):
        stat = path.stat()
        return [str(path.relative_to(bundle)), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]

    inputs = [fingerprint(path) for path in files]
    identity = {"job_id": ctx.job.id, "bundle": bundle.name}
    signature = {**identity, "inputs": hashlib.sha256(json.dumps(inputs).encode()).hexdigest()}
    if archive.is_symlink():
        raise ValueError("The archive destination must not be a symlink")
    if archive.exists():
        try:
            with zipfile.ZipFile(archive) as existing:
                previous = json.loads(existing.comment)
                if previous == signature:
                    ctx.check()
                    return {"path": str(archive), "kind": ARCHIVE_KIND, "storage": "artifacts"}
                if any(previous.get(key) != value for key, value in identity.items()):
                    raise ValueError("An unrelated archive already exists at the destination")
        except (zipfile.BadZipFile, ValueError, TypeError) as error:
            raise ValueError("The archive destination contains an unrecognized file") from error
    total = sum(item[3] for item in inputs)
    if shutil.disk_usage(bundle).free < total + 1024 * 1024:
        raise ValueError("Not enough free artifact storage to prepare the ZIP download")
    temporary = bundle / f".archive-{uuid4()}.tmp"
    completed = 0
    started = time.monotonic()
    last_report = 0.0

    def report(force=False):
        nonlocal last_report
        current = time.monotonic()
        if force or current - last_report >= 0.5:
            ctx.progress(
                100 * completed / max(1, total),
                phase="Preparing artifact ZIP download",
                completed_bytes=completed,
                total_bytes=total,
                bytes_per_second=completed / max(0.001, current - started),
                bundle_path=bundle.name,
            )
            last_report = current

    try:
        report(True)
        with zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True
        ) as output:
            for path, before in zip(files, inputs, strict=True):
                ctx.check()
                info = zipfile.ZipInfo.from_file(
                    path, arcname=str(Path(bundle.name) / path.relative_to(bundle)), strict_timestamps=False
                )
                info.compress_type = (
                    zipfile.ZIP_STORED
                    if path.suffix.lower() in {".mkv", ".mp4", ".png", ".jpg", ".jpeg", ".zip"}
                    else zipfile.ZIP_DEFLATED
                )
                with path.open("rb") as source, output.open(info, "w", force_zip64=True) as target:
                    while block := source.read(8 * 1024 * 1024):
                        ctx.check()
                        target.write(block)
                        completed += len(block)
                        report()
                if fingerprint(path) != before:
                    raise ValueError("An artifact changed while the archive was being prepared")
            output.comment = json.dumps(signature).encode()
        if [fingerprint(path) for path in files] != inputs:
            raise ValueError("The release directory changed while archiving")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        ctx.check()
        temporary.replace(archive)
        report(True)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": str(archive), "kind": ARCHIVE_KIND, "storage": "artifacts"}


def archive_artifacts(ctx):
    result = ctx.job.analysis.get("release_result", {})
    item = build_archive(ctx, result.get("bundle_path", ""))
    relative = ctx.artifact(Path(item["path"]), ARCHIVE_KIND, storage="artifacts")

    def save(db, job):
        current = job.analysis.get("release_result", {})
        if current.get("bundle_path") != result.get("bundle_path"):
            raise ValueError("The release directory changed before its archive was registered")
        artifacts = [a for a in current.get("artifacts", []) if a["kind"] != ARCHIVE_KIND]
        job.analysis = {
            **job.analysis,
            "release_result": {
                **current,
                "artifacts": [*artifacts, {**item, "path": relative}],
                "archive_path": relative,
            },
        }

    return save


def ensure_archives(db):
    """When opted in, prepare each release once; failures use explicit task retry."""
    from backend.app import queue
    from backend.app.services import enqueue
    from backend.app.system_settings import cancel_artifact_archives
    from shared.state import Stage

    queue.settings(db, lock=True)
    if not artifact_archives_enabled(db):
        cancel_artifact_archives(db)
        return

    for job in db.scalars(
        select(MovieJob)
        .where(MovieJob.deleted_at.is_(None), MovieJob.state == Stage.COMPLETE)
        .order_by(MovieJob.id)
        .with_for_update(key_share=True, skip_locked=True)
    ):
        result = job.analysis.get("release_result", {})
        bundle = result.get("bundle_path")
        if not bundle or job.analysis.get("artifact_archive_request", {}).get("bundle_path") == bundle:
            continue
        if any(item.get("kind") == ARCHIVE_KIND for item in result.get("artifacts", [])):
            continue
        if db.scalar(
            select(Task.id).where(
                Task.job_id == job.id, Task.lane.notin_(["quality", "metadata"]), Task.status.in_(["QUEUED", "RUNNING"])
            )
        ):
            continue
        task = enqueue(db, job, stage=Stage.ARCHIVING_ARTIFACTS)
        task.queue_priority = -100
        job.analysis = {
            **job.analysis,
            "artifact_archive_request": {"bundle_path": bundle, "task_id": task.id},
        }
