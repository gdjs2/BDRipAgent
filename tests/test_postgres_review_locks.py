"""Actual PostgreSQL lock conflicts; run only against an explicit isolated test database.

BDRIP_TEST_POSTGRES_URL=postgresql+psycopg://... pytest tests/test_postgres_review_locks.py
Every case owns a disposable schema; the production database is never used implicitly.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy import event as sql_event
from sqlalchemy.exc import OperationalError

from backend.app.services import event, get_job, reconcile
from shared import db as database
from shared.db import Base
from shared.models import Event, MovieJob, MovieTrack, Task, now
from worker.pipeline import track_analysis
from worker.runtime import Interrupted


@pytest.fixture
def postgres(monkeypatch):
    url = os.environ.get("BDRIP_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set BDRIP_TEST_POSTGRES_URL to an isolated PostgreSQL database")
    schema = "lock_test_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        url,
        connect_args={"options": f"-c search_path={schema} -c lock_timeout=4000 -c statement_timeout=8000"},
    )
    monkeypatch.setattr(database, "engine", lambda: engine)
    Base.metadata.create_all(engine)
    with database.session() as db:
        job = MovieJob(
            source_path="test.mkv",
            source_size=1,
            source_mtime_ns="1",
            title="Lock fixture",
            release_name="fixture",
            state="ENCODING",
            analysis={"encoded_path": "retain.mkv"},
        )
        db.add(job)
        db.flush()
        task = Task(
            job_id=job.id,
            type="review_tracks",
            stage="ANALYZING_TRACKS",
            lane="tracks",
            status="RUNNING",
            run_token="lease",
            heartbeat_at=now(),
        )
        db.add(task)
        db.commit()
        ctx = SimpleNamespace(job=job, task_id=task.id, token="lease", check=lambda: None)
    try:
        yield engine, ctx
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_progress_event_and_track_checkpoint_can_commit_together(postgres, monkeypatch):
    engine, ctx = postgres
    task_locked, job_locked = threading.Event(), threading.Event()
    original = track_analysis.get_job

    def lock_job(*args, **kwargs):
        job = original(*args, **kwargs)
        job_locked.set()
        return job

    monkeypatch.setattr(track_analysis, "get_job", lock_job)
    result = {"tracks": [{"track_id": 1, "kind": "audio", "language": "eng"}]}

    def progress():
        with database.session() as db:
            task = db.scalar(select(Task).where(Task.id == ctx.task_id).with_for_update())
            task_locked.set()
            assert job_locked.wait(3)
            task.progress = 55
            event(db, task.job_id, "task_progress", task_id=task.id, progress=55)
            db.commit()  # FK check must not block behind the checkpoint's job lock.

    def checkpoint():
        assert task_locked.wait(3)
        track_analysis.checkpoint(ctx, result)

    with ThreadPoolExecutor(max_workers=2) as executor:
        a, b = executor.submit(progress), executor.submit(checkpoint)
        a.result(timeout=10)
        b.result(timeout=10)
    with database.session() as db:
        assert db.get(Task, ctx.task_id).progress == 55
        assert db.get(MovieJob, ctx.job.id).analysis["encoded_path"] == "retain.mkv"
        assert db.scalar(select(MovieTrack)).info["language"] == "eng"
        assert {e.type for e in db.scalars(select(Event))} == {"task_progress", "tracks_updated"}


def test_job_lock_still_excludes_another_job_writer(postgres):
    _, ctx = postgres
    with database.session() as owner:
        get_job(owner, ctx.job.id, lock=True)
        with database.session() as contender:
            with pytest.raises(OperationalError) as error:
                contender.scalar(
                    select(MovieJob)
                    .where(MovieJob.id == ctx.job.id)
                    .with_for_update(key_share=True, nowait=True)
                )
            assert error.value.orig.sqlstate == "55P03"


def test_checkpoint_does_not_accept_cancelled_task(postgres):
    _, ctx = postgres
    with database.session() as db:
        db.get(Task, ctx.task_id).cancel_requested = True
        db.commit()
    with pytest.raises(Interrupted):
        track_analysis.checkpoint(ctx, {"tracks": []})
    with database.session() as db:
        assert "tracks" not in db.get(MovieJob, ctx.job.id).analysis


def test_recovery_skips_locked_job_without_holding_its_task(postgres):
    _, ctx = postgres
    with database.session() as db:
        db.get(Task, ctx.task_id).heartbeat_at = now() - timedelta(days=1)
        db.commit()
    with database.session() as checkpoint:
        get_job(checkpoint, ctx.job.id, lock=True)
        with database.session() as recovery:
            # Block the commit to inspect the locks held by the whole recovery transaction.
            recovery.commit = lambda: None
            reconcile(recovery)
            with database.session() as probe:
                task = probe.scalar(select(Task).where(Task.id == ctx.task_id).with_for_update(nowait=True))
                assert task.status == "RUNNING"
    with database.session() as recovery:
        reconcile(recovery)
    with database.session() as db:
        assert db.get(Task, ctx.task_id).status == "FAILED"


def test_recovery_rechecks_heartbeat_after_stale_scan(postgres):
    engine, ctx = postgres
    with database.session() as db:
        db.get(Task, ctx.task_id).heartbeat_at = now() - timedelta(days=1)
        db.commit()

    def refresh_after_scan(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT tasks.id, tasks.job_id"):
            with database.session() as heartbeat:
                heartbeat.get(Task, ctx.task_id).heartbeat_at = now()
                heartbeat.commit()

    sql_event.listen(engine, "after_cursor_execute", refresh_after_scan)
    try:
        with database.session() as recovery:
            reconcile(recovery)
    finally:
        sql_event.remove(engine, "after_cursor_execute", refresh_after_scan)
    with database.session() as db:
        assert db.get(Task, ctx.task_id).status == "RUNNING"


def test_encoding_resume_admission_serializes_concurrent_requests(postgres):
    from backend.app import queue
    from backend.app.main import set_encoding_pause

    ids = []
    with database.session() as db:
        config = queue.settings(db, lock=True)
        config.max_encoding_tasks = 2
        for index in range(3):
            job = MovieJob(
                source_path="encode.mkv",
                source_size=1,
                source_mtime_ns="1",
                title=f"Encode {index}",
                release_name="fixture",
                state="ENCODING",
            )
            db.add(job)
            db.flush()
            task = Task(
                job_id=job.id,
                type="encode",
                stage="ENCODING",
                status="RUNNING",
                can_pause=True,
                pause_requested=index < 2,
                paused_at=now() if index < 2 else None,
                started_at=now() - timedelta(seconds=3 - index),
            )
            db.add(task)
            db.flush()
            ids.append(task.id)
        db.commit()

    ready = threading.Barrier(2)

    def resume(ident):
        ready.wait(timeout=3)
        with database.session() as db:
            return set_encoding_pause(db, ident, False)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(resume, ids[:2]))
    assert sum(not row["pause_requested"] for row in results) == 1
    with database.session() as db:
        running = db.scalars(select(Task).where(Task.id.in_(ids))).all()
        assert sum(queue.encoding_slot_taken(task) for task in running) == 2
        assert sum(task.pause_requested and task.resume_requested_at is not None for task in running) == 1
