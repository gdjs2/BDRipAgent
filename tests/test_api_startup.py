from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from shared.config import get_settings
from shared.db import session
from shared.models import Event, MovieJob, QueueSettings, Task, now


def expired_encoding():
    with session() as db:
        job = MovieJob(
            source_path="Movie.mkv",
            source_size=14,
            source_mtime_ns="123",
            title="Movie",
            year=2026,
            release_name="Movie.2026.1080p.BluRay.x265-WiKi",
            state="ENCODING",
        )
        db.add(job)
        db.flush()
        task = Task(
            job_id=job.id,
            type="encode",
            stage="ENCODING",
            status="RUNNING",
            run_token=str(uuid4()),
            worker_id="existing-encoder",
            started_at=now() - timedelta(days=2),
            heartbeat_at=now() - timedelta(days=1),
            can_pause=True,
            progress=42,
        )
        db.add(task)
        db.commit()
        return job.id, task.id


def test_sidecar_startup_skips_maintenance_and_preserves_existing_encoding(environment, monkeypatch):
    from backend.app import main, release_defaults, screenshot_sharing
    from backend.app.services import serialize

    job_id, task_id = expired_encoding()
    with session() as db:
        before_job = serialize(db.get(MovieJob, job_id))
        before_task = serialize(db.get(Task, task_id))

    monkeypatch.setenv("API_STARTUP_MAINTENANCE", "false")
    get_settings.cache_clear()
    assert get_settings().api_startup_maintenance is False

    def unexpected_maintenance(*args, **kwargs):
        raise AssertionError("Sidecar startup must not maintain the existing deployment")

    monkeypatch.setattr(main.queue, "settings", unexpected_maintenance)
    monkeypatch.setattr(main, "seed_existing_release_details", unexpected_maintenance)
    monkeypatch.setattr(release_defaults, "seed_existing_approvals", unexpected_maintenance)
    monkeypatch.setattr(screenshot_sharing, "seed_existing_best", unexpected_maintenance)
    monkeypatch.setattr(main, "reconcile", unexpected_maintenance)
    monkeypatch.setattr(main, "manifest", unexpected_maintenance)

    with TestClient(main.app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    with session() as db:
        assert serialize(db.get(MovieJob, job_id)) == before_job
        assert serialize(db.get(Task, task_id)) == before_task
        assert db.scalar(select(func.count()).select_from(Event)) == 0
        assert db.get(QueueSettings, 1) is None
    assert not list(environment.workspace_root.iterdir())


def test_default_startup_still_reconciles_expired_leases_and_writes_manifests(environment, monkeypatch):
    from backend.app.main import app

    monkeypatch.delenv("API_STARTUP_MAINTENANCE", raising=False)
    get_settings.cache_clear()
    assert get_settings().api_startup_maintenance is True
    job_id, task_id = expired_encoding()

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

    with session() as db:
        task = db.get(Task, task_id)
        assert task.status == "FAILED"
        assert task.run_token is None
        assert not task.can_pause
        assert task.error_message == "Worker lease expired; task interrupted. Retry resumes this stage."
        assert db.scalar(select(Event).where(Event.job_id == job_id, Event.type == "task_failed"))
        assert db.get(QueueSettings, 1) is not None
    assert (environment.workspace_root / job_id / "manifest.yaml").is_file()
