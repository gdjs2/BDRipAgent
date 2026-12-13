"""Task-owned mux files. Only the lease-fenced database commit publishes a final."""

import fcntl
import hashlib
import json
import logging
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select

from backend.app.services import event
from shared.db import session
from shared.file_capture import capture_entry, captured_matches
from shared.models import Artifact, MovieJob, Task
from shared.paths import contained, job_dir, write_json
from worker.pipeline.validation import file_stamp


@contextmanager
def begin_mux(ctx):
    directory = contained(
        job_dir(ctx.settings.completed_root, ctx.job.id), f"mux-attempts/{UUID(ctx.task_id)}"
    )
    name = f"{ctx.job.release_name}.mkv"
    if Path(name).name != name:
        raise ValueError("Invalid release filename")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    output = directory / name
    with output.open("x+b") as stream:
        created = file_stamp(os.fstat(stream.fileno()))
        write_json(directory / ".pending.json", {"task": ctx.task_id, "name": name, "inode": created[:2]})
        # Native tools write only the exclusively created inode, not a subsequently
        # substituted pathname. No rename or hardlink capability is required.
        yield output, Path(f"/proc/{os.getpid()}/fd/{stream.fileno()}")
        os.fsync(stream.fileno())


def seal_mux(ctx, output, inspected):
    if file_stamp(output.lstat()) != inspected:
        raise ValueError("The mux candidate changed during inspection")
    write_json(
        output.parent / ".pending.json",
        {"task": ctx.task_id, "name": output.name, "inode": inspected[:2], "inspected": inspected},
    )


def publish_mux(ctx, db, job, output, inspected, smoke):
    if file_stamp(output.lstat()) != inspected:
        raise ValueError("The inspected mux candidate changed before publication")
    relative = str(output.relative_to(ctx.settings.completed_root))
    kind = "SMOKE_TEST_MKV" if smoke else "FINAL_MKV"
    row = Artifact(
        job_id=job.id,
        task_id=ctx.task_id,
        path=relative,
        storage="completed",
        artifact_type=kind,
        size=inspected[2],
    )
    db.add(row)
    db.flush()
    event(db, job.id, "artifact_created", artifact_id=row.id, artifact_type=kind)
    return relative


def read_receipt(directory, task_id):
    marker = directory / ".pending.json"
    if marker.is_symlink() or not marker.is_file():
        return None
    try:
        receipt = json.loads(marker.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(receipt, dict) or receipt.get("task") != task_id:
        return None
    name = receipt.get("name")
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".mkv"):
        return None
    return receipt


def discard_sealed(directory_fd, relative, receipt):
    inspected = receipt.get("inspected")
    if not isinstance(inspected, list) or len(inspected) != 5 or inspected[:2] != receipt.get("inode"):
        return  # Inode alone cannot distinguish an operator's later in-place copy.
    name = receipt["name"]
    info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or file_stamp(info) != inspected:
        return
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        if file_stamp(os.fstat(fd)) != inspected:
            return
        digest = hashlib.file_digest(stream, "sha256").digest()
        if file_stamp(os.fstat(fd)) != inspected:
            return
        # Claim the leaf itself: even an operator whose cwd is the original
        # attempt directory can no longer replace the entry we are checking.
        temporary = f".reaping-{uuid4().hex}"
        with capture_entry(directory_fd, (*relative.parts, name), temporary) as (private, recovery):
            if captured_matches(stream, info, digest, private, name):
                os.unlink(name, dir_fd=private)
                os.unlink(".pending.json", dir_fd=directory_fd)
            else:
                try:
                    os.link(name, name, src_dir_fd=private, dst_dir_fd=directory_fd, follow_symlinks=False)
                except OSError:
                    logging.getLogger(__name__).warning("Changed mux candidate preserved at %s", recovery)
                else:
                    os.unlink(name, dir_fd=private)


def reap_attempt(settings, job_id, directory, directory_fd):
    task_id = directory.name
    # Use the opened parent for both receipts and capture, not a path an
    # operator may have replaced while we checked database ownership.
    pinned_dir = Path(f"/proc/self/fd/{directory_fd}")
    receipt = read_receipt(pinned_dir, task_id)
    if not receipt:
        return
    with session() as db:
        job = db.scalar(
            select(MovieJob).where(MovieJob.id == job_id).with_for_update(key_share=True, skip_locked=True)
        )
        if not job or job.deleted_at:
            return
        task = db.get(Task, task_id)
        if not task or task.job_id != job.id or task.type != "mux" or task.status in ("QUEUED", "RUNNING"):
            return
        prefix = str(directory.relative_to(settings.completed_root)) + "/"
        keep = (job.analysis.get("final_path") or "").startswith(prefix) or db.scalar(
            select(Artifact.id).where(
                Artifact.job_id == job.id, Artifact.storage == "completed", Artifact.path.startswith(prefix)
            )
        )
        if keep:
            (pinned_dir / ".pending.json").unlink(missing_ok=True)
            return
        if task.status not in ("FAILED", "CANCELLED"):
            return
    # A failed/cancelled task is terminal, and retries always get new IDs.
    # No DB lock is held while hashing. flock serializes only cleaners of this
    # exact attempt, not unrelated jobs, scheduling, validation or publication.
    discard_sealed(directory_fd, directory.relative_to(settings.completed_root), receipt)
    try:
        if os.path.samestat(directory.lstat(), os.fstat(directory_fd)):
            directory.rmdir()
    except OSError:
        pass  # A preserved or newly arrived entry remains; never recurse.


def reap_pending_muxes(settings, job_id):
    root = job_dir(settings.completed_root, job_id) / "mux-attempts"
    if root.is_symlink() or not root.is_dir():
        return
    for directory in root.iterdir():
        if directory.is_symlink() or not directory.is_dir() or not (directory / ".pending.json").is_file():
            continue
        try:
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                reap_attempt(settings, job_id, directory, fd)
            finally:
                os.close(fd)
        except (BlockingIOError, FileNotFoundError):
            continue
        except (OSError, ValueError):
            logging.getLogger(__name__).exception("Mux cleanup deferred for %s", directory)
