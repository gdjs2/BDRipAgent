"""Bounded, atomic source uploads; incomplete files never become movie sources."""

import errno
import os
from uuid import uuid4

import av
from fastapi import HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from backend.app import queue
from backend.app.incoming import directory, parts
from shared.config import get_settings
from shared.db import session
from shared.models import MovieJob

UPLOAD_PREFIX = ".incoming-upload-"


def validate_video(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        with os.fdopen(os.dup(fd), "rb") as stream, av.open(stream, format="matroska") as media:
            if len(media.streams.video) != 1:
                raise ValueError("Choose an MKV containing exactly one video stream")
            video = media.streams.video[0]
            if not video.codec_context.width or not video.codec_context.height:
                raise ValueError("The MKV video properties could not be read")
            if not any(packet.size for packet in media.demux(video)):
                raise ValueError("The MKV contains no readable video packets")
    except av.FFmpegError as error:
        raise ValueError("This file is not a readable MKV video") from error


def publish(fd, folder, temporary, path, filename, size):
    validate_video(fd)
    relative = "/".join([*parts(path, root=True), filename])
    with session() as db:
        queue.settings(db, lock=True)
        if db.scalar(
            select(MovieJob.id).where(MovieJob.source_path == relative, MovieJob.deleted_at.is_(None))
        ):
            raise ValueError(
                "This filename is reserved by retained jobs. Choose a different filename or folder."
            )
        # Recheck the directory after the transfer; an operator may have moved it.
        with directory(path) as current:
            before, after = os.fstat(folder), os.fstat(current)
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise ValueError("The destination directory changed during upload")
        os.fsync(fd)
        try:
            # Linking is atomic and never replaces an existing source, including a symlink.
            os.link(temporary, filename, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        except FileExistsError:
            raise ValueError(
                "A file with this name already exists. Existing files are never overwritten."
            ) from None
        os.fsync(folder)
        db.commit()
    return {"path": relative, "size": size, "uploaded": True}


async def receive_upload(request, path, filename):
    if (
        not filename
        or filename.startswith(".")
        or "/" in filename
        or "\\" in filename
        or any(ord(c) < 32 for c in filename)
        or len(filename.encode()) > 255
    ):
        raise ValueError("Provide a video filename without directory components or hidden-file prefixes")
    if not filename.lower().endswith(".mkv"):
        raise ValueError("The current ripping workflow accepts MKV video files")
    parts(path, root=True)
    relative = "/".join([*parts(path, root=True), filename])
    with session() as db:
        if db.scalar(
            select(MovieJob.id).where(MovieJob.source_path == relative, MovieJob.deleted_at.is_(None))
        ):
            raise ValueError(
                "This filename is reserved by retained jobs. Choose a different filename or folder."
            )
    limit = get_settings().incoming_upload_max_bytes
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > limit):
        raise HTTPException(413, "Video exceeds the incoming upload size limit")
    temporary = UPLOAD_PREFIX + uuid4().hex + ".part"
    with directory(path) as folder:
        try:
            os.stat(filename, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise ValueError("A file with this name already exists. Existing files are never overwritten.")
        available = os.fstatvfs(folder)
        if declared and int(declared) > available.f_bavail * available.f_frsize:
            raise HTTPException(507, "Incoming storage does not have enough free space for this video")
        fd = None
        try:
            fd = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
            size = 0
            with os.fdopen(os.dup(fd), "wb") as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, "Video exceeds the incoming upload size limit")
                    await run_in_threadpool(output.write, chunk)
            if not size:
                raise ValueError("This video file is empty")
            return await run_in_threadpool(publish, fd, folder, temporary, path, filename, size)
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                raise HTTPException(
                    507, "Incoming storage is full; the incomplete upload was removed"
                ) from None
            if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
                raise ValueError("Incoming storage is not writable by the API service") from None
            raise
        finally:
            if fd is not None:
                os.close(fd)
                try:
                    os.unlink(temporary, dir_fd=folder)
                except FileNotFoundError:
                    pass
