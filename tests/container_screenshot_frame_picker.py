"""Disposable native-video API/worker fixture for the frame-picker browser check."""

import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select

from shared.db import session
from shared.models import MovieJob, Task
from tests.conftest import environment, new_job
from tests.test_screenshot_frame_picker import picker
from worker.tasks import execute


def main():
    with (
        tempfile.TemporaryDirectory(prefix="frame-picker-browser-") as folder,
        pytest.MonkeyPatch.context() as patch,
    ):
        setup = environment.__wrapped__(Path(folder), patch)
        settings = next(setup)
        stop = threading.Event()
        try:
            from backend.app.main import app

            with TestClient(app) as client:
                client.headers["Authorization"] = f"Bearer {settings.api_token}"
                job = new_job.__wrapped__(client, settings)
                picker.__wrapped__(client, job, settings, SimpleNamespace(param="libx265"))
                # Exercise automatic indexing of a job produced before the index existed.
                with session() as db:
                    stored = db.get(MovieJob, job["id"])
                    stored.analysis = {
                        key: value for key, value in stored.analysis.items() if key != "frame_preview_index"
                    }
                    db.commit()

            def work():
                while not stop.wait(0.1):
                    with session() as db:
                        ids = db.scalars(
                            select(Task.id).where(
                                Task.status == "QUEUED",
                                Task.type.in_(["capture_screenshot", "index_screenshot_frames"]),
                            )
                        ).all()
                    for ident in ids:
                        with session() as db:
                            if db.get(Task, ident).type == "index_screenshot_frames":
                                time.sleep(3)  # Let the browser navigate while an old job is indexing.
                        execute(ident)

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            uvicorn.run(app, host="0.0.0.0", port=8000)
        finally:
            stop.set()
            setup.close()


if __name__ == "__main__":
    main()
