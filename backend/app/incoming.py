"""Operator-managed incoming files, fenced against job creation and path traversal."""

import errno
import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import queue
from shared.config import get_settings
from shared.db import get_db
from shared.models import MovieJob

router = APIRouter()
DB = Annotated[Session, Depends(get_db)]


def parts(value, *, root=False):
    path = PurePosixPath(value)
    if "\x00" in value or "\\" in value or path.is_absolute() or ".." in path.parts:
        raise ValueError("Use a relative incoming path without traversal")
    if not root and (not path.parts or value.endswith("/")):
        raise ValueError("Choose an incoming file")
    return path.parts


@contextmanager
def directory(value):
    segments = parts(value, root=True)
    fd = None
    try:
        fd = os.open(get_settings().source_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for segment in segments:
            child = os.open(segment, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    except OSError as error:
        raise ValueError(
            "Incoming directory is unavailable; symlink directories cannot be managed"
        ) from error
    finally:
        if fd is not None:
            os.close(fd)


def version(info):
    return hashlib.sha256(
        f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}".encode()
    ).hexdigest()


def owners(db):
    result = {}
    for job in db.execute(
        select(MovieJob.id, MovieJob.title, MovieJob.state, MovieJob.source_path).where(
            MovieJob.deleted_at.is_(None)
        )
    ):
        result.setdefault(job.source_path, []).append({"id": job.id, "title": job.title, "state": job.state})
    return result


@router.get("/incoming")
def browse(db: DB, path: str = ""):
    prefix = "/".join(parts(path, root=True))
    usage = owners(db)
    entries = []
    with directory(prefix) as fd:
        for name in sorted(os.listdir(fd)):
            if name.startswith(".incoming-upload-"):
                continue
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            relative = f"{prefix}/{name}" if prefix else name
            kind = (
                "directory"
                if stat.S_ISDIR(info.st_mode)
                else "file"
                if stat.S_ISREG(info.st_mode)
                else "link"
            )
            jobs = usage.get(relative, [])
            reason = (
                "Used by retained jobs. Remove those jobs before deleting their source."
                if jobs
                else "Only regular files can be deleted."
                if kind != "file"
                else None
            )
            entries.append(
                {
                    "name": name,
                    "path": relative,
                    "kind": kind,
                    "size": info.st_size,
                    "modified_at": info.st_mtime,
                    "version": version(info),
                    "jobs": jobs,
                    "can_delete": reason is None,
                    "reason": reason,
                }
            )
    return {"path": prefix, "entries": entries, "upload_max_bytes": get_settings().incoming_upload_max_bytes}


@router.post("/incoming/upload", status_code=201)
async def upload_video(request: Request, filename: str, path: str = ""):
    from backend.app.incoming_uploads import receive_upload

    return await receive_upload(request, path, filename)


class DeleteIncoming(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=4096)
    version: str = Field(min_length=64, max_length=64)
    confirm: str = Field(min_length=1, max_length=4096)


@router.delete("/incoming/files")
def delete_file(body: DeleteIncoming, db: DB):
    segments = parts(body.path)
    if segments[-1].startswith(".incoming-upload-"):
        raise ValueError("Incomplete uploads cannot be deleted through the file browser")
    relative = "/".join(segments)
    if body.confirm != relative:
        raise ValueError("Confirm the exact incoming file path")
    queue.settings(db, lock=True)
    if db.scalar(select(MovieJob.id).where(MovieJob.source_path == relative, MovieJob.deleted_at.is_(None))):
        raise ValueError("This source is used by retained jobs. Remove those jobs before deleting it.")
    with directory("/".join(segments[:-1])) as fd:
        try:
            info = os.stat(segments[-1], dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Only regular incoming files can be deleted; symlinks are not followed")
            if version(info) != body.version:
                raise ValueError("The incoming file changed. Refresh the directory before deleting it.")
            os.unlink(segments[-1], dir_fd=fd)
        except FileNotFoundError:
            raise HTTPException(404, "Incoming file no longer exists") from None
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
                raise ValueError("Incoming storage is read-only or not writable by the API service") from None
            raise
    db.commit()
    return {"deleted": True, "path": relative}
