import asyncio
from threading import Event as ThreadEvent

from fastapi.testclient import TestClient

from shared.config import get_settings
from shared.db import session
from shared.models import MovieJob, Task
from tests.test_api_startup import expired_encoding


def test_title_loop_runs_without_general_startup_maintenance(environment, monkeypatch):
    from backend.app import job_title, main
    from backend.app.services import serialize

    job_id, task_id = expired_encoding()
    with session() as db:
        original_job = serialize(db.get(MovieJob, job_id))
        original_task = serialize(db.get(Task, task_id))
    checked = ThreadEvent()

    def title_only(db):
        checked.set()
        return []

    def unexpected_maintenance(*args, **kwargs):
        raise AssertionError("Title maintenance must not reconcile worker leases")

    monkeypatch.setattr(job_title, "reconcile_pending_titles", title_only)
    monkeypatch.setattr(main, "reconcile", unexpected_maintenance)
    monkeypatch.setattr(main, "seed_existing_release_details", unexpected_maintenance)
    monkeypatch.setenv("API_STARTUP_MAINTENANCE", "false")
    monkeypatch.setenv("TITLE_RECONCILIATION_ENABLED", "true")
    get_settings.cache_clear()
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert checked.wait(5), "Title intents must progress without browser polling"
    with session() as db:
        assert serialize(db.get(MovieJob, job_id)) == original_job
        assert serialize(db.get(Task, task_id)) == original_task


def test_disabled_title_loop_does_not_start(environment, monkeypatch):
    from backend.app import main, title_maintenance

    async def unexpected_loop():
        raise AssertionError("The title loop was disabled")

    monkeypatch.setattr(title_maintenance, "maintain_titles", unexpected_loop)
    monkeypatch.setenv("API_STARTUP_MAINTENANCE", "false")
    assert get_settings().title_reconciliation_enabled is False
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200


def test_shutdown_waits_for_inflight_title_transaction(monkeypatch):
    from backend.app import title_maintenance

    started, finish, completed = ThreadEvent(), ThreadEvent(), ThreadEvent()

    def transaction():
        started.set()
        assert finish.wait(5)
        completed.set()

    monkeypatch.setattr(title_maintenance, "reconcile_once", transaction)

    async def scenario():
        loop = asyncio.create_task(title_maintenance.maintain_titles())
        try:
            assert await asyncio.to_thread(started.wait, 5)
            loop.cancel()
            await asyncio.sleep(0)
            assert not loop.done(), "An in-flight transaction must finish before shutdown"
        finally:
            finish.set()
        try:
            await loop
        except asyncio.CancelledError:
            pass
        assert completed.is_set()

    asyncio.run(scenario())
