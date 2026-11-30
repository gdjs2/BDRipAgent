from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from shared.config import get_settings
from shared.db import engine, session
from shared.models import MovieJob, Task, now


def test_resume_queue_migration_preserves_live_pause_state(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/resume-upgrade.sqlite")
    get_settings.cache_clear()
    engine.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0012")
        paused = now()
        with engine().begin() as connection:
            connection.execute(
                MovieJob.__table__.insert().values(
                    id="job",
                    source_path="fixture.mkv",
                    source_size=1,
                    source_mtime_ns="1",
                    title="Migration fixture",
                    release_name="Fixture-WiKi",
                    state="ENCODING",
                )
            )
            connection.execute(
                Task.__table__.insert().values(
                    id="encode",
                    job_id="job",
                    type="encode",
                    stage="ENCODING",
                    status="RUNNING",
                    can_pause=True,
                    pause_requested=True,
                    paused_at=paused,
                    run_token="lease",
                )
            )
        command.upgrade(config, "head")
        command.check(config)
        with session() as db:
            task = db.get(Task, "encode")
            assert task.status == "RUNNING" and task.can_pause and task.pause_requested
            assert task.paused_at.replace(tzinfo=paused.tzinfo) == paused
            assert task.resume_requested_at is None and task.run_token == "lease"
            task.resume_requested_at = now()
            db.commit()
        command.downgrade(config, "0012")
        with engine().connect() as connection:
            row = connection.execute(text("SELECT * FROM tasks WHERE id='encode'")).mappings().one()
            assert row["status"] == "RUNNING" and row["pause_requested"]
            assert "resume_requested_at" not in row
        command.upgrade(config, "head")
        command.check(config)
    finally:
        engine().dispose()
        engine.cache_clear()
        get_settings.cache_clear()
