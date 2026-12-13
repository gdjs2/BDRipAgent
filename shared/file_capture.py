"""Capture a public filesystem entry before verifying and unlinking it privately."""

import errno
import hashlib
import os
from contextlib import contextmanager


class ChangedCapture(ValueError):
    """The API has already reported the disposition of the captured entry."""


@contextmanager
def capture_entry(parent, segments, temporary):
    name = segments[-1]
    os.mkdir(temporary, mode=0o700, dir_fd=parent)
    try:
        private = os.open(temporary, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            recovery_path = "/".join((*segments[:-1], temporary, name))
            # A directory cannot be renamed over a regular file. Even if the leaf
            # changed after the API checked it, never relocate an operator's tree.
            placeholder = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=private)
            try:
                os.rename(name, name, src_dir_fd=parent, dst_dir_fd=private)
            except OSError as error:
                if not os.path.samestat(
                    os.fstat(placeholder), os.stat(name, dir_fd=private, follow_symlinks=False)
                ):
                    raise ValueError(f"Capture not confirmed. Inspect {recovery_path} on storage.") from error
                os.unlink(name, dir_fd=private)
                if error.errno in (errno.ENOTDIR, errno.EISDIR):
                    raise ValueError("The file changed into a directory; nothing was deleted.") from error
                raise
            finally:
                os.close(placeholder)
            try:
                yield private, recovery_path
            except ChangedCapture:
                raise
            except Exception as error:
                raise ValueError(
                    f"Deletion not completed. Inspect the captured entry at {recovery_path} on storage."
                ) from error
        finally:
            os.close(private)
    finally:
        try:
            os.rmdir(temporary, dir_fd=parent)
        except OSError as error:
            if error.errno != errno.ENOTEMPTY:
                raise


def captured_matches(stream, original, digest, private, name):
    """Rename may change ctime. Compare content across the rename and detect writes during verification."""
    captured = os.stat(name, dir_fd=private, follow_symlinks=False)
    if (
        not os.path.samestat(captured, original)
        or captured.st_size != original.st_size
        or captured.st_mtime_ns != original.st_mtime_ns
    ):
        return False
    stream.seek(0)
    return (
        hashlib.file_digest(stream, "sha256").digest() == digest
        and os.fstat(stream.fileno()).st_ctime_ns == captured.st_ctime_ns
    )
