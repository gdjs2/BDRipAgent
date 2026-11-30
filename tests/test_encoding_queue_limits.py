from datetime import timedelta

import pytest

from backend.app import queue
from shared.db import session
from shared.models import Task, now
from tests.test_queue_pools import offered, tasks_for


def test_pending_order_compares_instants_across_database_time_zones():
    from datetime import UTC, datetime, timezone
    from types import SimpleNamespace

    first = datetime(2026, 11, 30, 10, tzinfo=UTC)
    queued = SimpleNamespace(
        id="queued",
        status="QUEUED",
        queue_priority=0,
        created_at=first.replace(tzinfo=None),
        started_at=None,
    )
    resume = SimpleNamespace(
        id="resume",
        status="RUNNING",
        queue_priority=0,
        created_at=first,
        started_at=first,
        resume_requested_at=(first + timedelta(minutes=1)).astimezone(timezone(timedelta(hours=-8))),
    )
    assert queue.encoding_order(queued) < queue.encoding_order(resume)


def running_encodes(client, environment, count):
    ids = tasks_for(client, environment, ["encode"] * count)
    assert client.patch("/api/queue", json={"max_encoding_tasks": count}).status_code == 200
    with session() as db:
        start = now() - timedelta(minutes=10)
        for index, ident in enumerate(ids):
            task = db.get(Task, ident)
            task.status, task.can_pause = "RUNNING", True
            task.started_at = start + timedelta(seconds=index)
        db.commit()
    return ids


def state(client, ident):
    return client.get(f"/api/tasks/{ident}").json()


def acknowledge_pauses(ids):
    with session() as db:
        for ident in ids:
            task = db.get(Task, ident)
            assert task.pause_requested
            task.paused_at = now()
        db.commit()


def schedule():
    with session() as db:
        queue.rebalance_encodings(db, queue.settings(db, lock=True))
        db.commit()


def test_resume_cannot_bypass_a_reduced_encoding_limit(client, environment):
    ids = running_encodes(client, environment, 3)
    assert client.post(f"/api/tasks/{ids[0]}/pause", json={}).status_code == 202
    acknowledge_pauses(ids[:1])
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    result = client.post(f"/api/tasks/{ids[0]}/resume", json={})
    assert result.status_code == 202
    assert result.json()["pause_requested"], "Resume must wait for an encoding slot"
    assert result.json()["resume_requested_at"]
    assert client.get("/api/queue").json()["running_encoding_tasks"] == 2
    with session() as db:
        db.get(Task, ids[1]).status = "SUCCEEDED"
        db.commit()
    schedule()
    assert not state(client, ids[0])["pause_requested"]
    assert client.get("/api/queue").json()["running_encoding_tasks"] == 2


@pytest.mark.parametrize("count,limit", [(3, 2), (5, 2), (4, 1)])
def test_lower_limits_pause_newest_encodes_without_cascading(client, environment, count, limit):
    ids = running_encodes(client, environment, count)
    assert client.patch("/api/queue", json={"max_encoding_tasks": limit}).status_code == 200
    assert [state(client, ident)["pause_requested"] for ident in ids] == [False] * limit + [True] * (
        count - limit
    )
    # Signal requests must not release capacity before the worker acknowledges a stop.
    assert client.get("/api/queue").json()["running_encoding_tasks"] == count
    schedule()
    assert not any(state(client, ident)["pause_requested"] for ident in ids[:limit])
    acknowledge_pauses(ids[limit:])
    schedule()
    assert client.get("/api/queue").json()["running_encoding_tasks"] == limit
    assert all(state(client, ident)["resume_requested_at"] for ident in ids[limit:])


def test_raising_limit_resumes_oldest_waiter_but_preserves_manual_pause(client, environment):
    ids = running_encodes(client, environment, 4)
    client.post(f"/api/tasks/{ids[3]}/pause", json={})
    acknowledge_pauses(ids[3:])
    client.patch("/api/queue", json={"max_encoding_tasks": 1})
    acknowledge_pauses(ids[1:3])
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    assert not state(client, ids[1])["pause_requested"]
    assert state(client, ids[2])["pause_requested"]
    assert state(client, ids[3])["pause_requested"]
    client.patch("/api/queue", json={"max_encoding_tasks": 4})
    assert not state(client, ids[2])["pause_requested"]
    assert state(client, ids[3])["pause_requested"]
    assert state(client, ids[3])["resume_requested_at"] is None


def test_older_queued_encode_precedes_a_later_resume_request(client, environment):
    ids = running_encodes(client, environment, 2)
    queued = tasks_for(client, environment, ["encode"])[0]
    client.post(f"/api/tasks/{ids[0]}/pause", json={})
    acknowledge_pauses(ids[:1])
    client.patch("/api/queue", json={"max_encoding_tasks": 1})
    client.post(f"/api/tasks/{ids[0]}/resume", json={})
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    assert state(client, ids[0])["pause_requested"]
    assert offered() == [queued]


def test_manual_pause_cancels_waiting_resume_and_queue_pause_blocks_admission(client, environment):
    ids = running_encodes(client, environment, 2)
    client.patch("/api/queue", json={"max_encoding_tasks": 1})
    acknowledge_pauses(ids[1:])
    client.patch("/api/queue", json={"paused": True, "max_encoding_tasks": 2})
    assert state(client, ids[1])["pause_requested"]
    client.post(f"/api/tasks/{ids[1]}/pause", json={})
    assert state(client, ids[1])["resume_requested_at"] is None
    client.patch("/api/queue", json={"paused": False})
    assert state(client, ids[1])["pause_requested"]
    client.post(f"/api/tasks/{ids[1]}/resume", json={})
    assert not state(client, ids[1])["pause_requested"]


def test_concurrent_resume_requests_reserve_only_one_free_slot(client, environment):
    from concurrent.futures import ThreadPoolExecutor

    ids = running_encodes(client, environment, 3)
    for ident in ids[:2]:
        client.post(f"/api/tasks/{ident}/pause", json={})
    acknowledge_pauses(ids[:2])
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda ident: client.post(f"/api/tasks/{ident}/resume", json={}), ids[:2]))
    assert all(response.status_code == 202 for response in responses)
    assert sum(not state(client, ident)["pause_requested"] for ident in ids[:2]) == 1
    assert client.get("/api/queue").json()["running_encoding_tasks"] == 2


def test_raising_limit_dispatches_earliest_pending_encodes(client, environment, monkeypatch):
    from worker.tasks import dispatch, execute

    ids = tasks_for(client, environment, ["encode"] * 5)
    sent = []
    monkeypatch.setattr(execute, "apply_async", lambda **kwargs: sent.append(kwargs["args"][0]))
    client.patch("/api/queue", json={"max_encoding_tasks": 3})
    dispatch()
    assert [ident for ident in sent if ident in ids] == ids[:3]
    before = list(sent)
    dispatch()
    assert sent == before  # An admitted broker delivery is not duplicated on the next poll.


@pytest.fixture
def native_encodes(client, environment, monkeypatch):
    import sys
    import threading

    from tests.test_encoding_pause import wait_for
    from worker.pipeline.stages import HANDLERS
    from worker.tasks import execute

    ids = tasks_for(client, environment, ["encode"] * 3)
    client.patch("/api/queue", json={"max_encoding_tasks": 3})
    roots, threads = [], []

    def work(ctx):
        ctx.run(
            [
                sys.executable,
                "-c",
                "import os,time\nfrom pathlib import Path\nPath('pid').write_text(str(os.getpid()))\nwhile not Path('finish').exists():\n with Path('ticks').open('a') as out: out.write('tick\\n')\n time.sleep(0.05)",
            ],
            pausable=True,
        )

    def advance(db, job):
        job.state = "WAITING_FOR_ENCODE_SELECTION"

    monkeypatch.setitem(HANDLERS, "encode", work)
    monkeypatch.setattr("worker.tasks.advance", advance)
    try:
        for ident in ids:
            root = environment.workspace_root / state(client, ident)["job_id"]
            roots.append(root)
            thread = threading.Thread(target=execute, args=(ident,), daemon=True)
            threads.append(thread)
            thread.start()
            wait_for(lambda: state(client, ident)["can_pause"] and (root / "ticks").exists())
        yield ids, roots
    finally:
        for root in roots:
            (root / "finish").touch()
        for ident in ids:
            if state(client, ident)["status"] == "RUNNING":
                client.post(f"/api/tasks/{ident}/cancel", json={})
        for thread in threads:
            thread.join(15)
            assert not thread.is_alive()


def test_native_resume_waits_until_another_encoder_finishes(client, native_encodes):
    import time

    from tests.test_encoding_pause import process_state, wait_for

    ids, roots = native_encodes
    pid = int((roots[0] / "pid").read_text())
    client.post(f"/api/tasks/{ids[0]}/pause", json={})
    wait_for(lambda: state(client, ids[0])["paused_at"] and process_state(pid) == "T")
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    client.post(f"/api/tasks/{ids[0]}/resume", json={})
    ticks = (roots[0] / "ticks").read_text()
    time.sleep(1.3)
    assert process_state(pid) == "T" and (roots[0] / "ticks").read_text() == ticks
    assert client.get("/api/queue").json()["running_encoding_tasks"] == 2
    (roots[1] / "finish").touch()
    wait_for(lambda: state(client, ids[1])["status"] == "SUCCEEDED")
    wait_for(lambda: not state(client, ids[0])["paused_at"] and (roots[0] / "ticks").read_text() != ticks)
    assert int((roots[0] / "pid").read_text()) == pid
    assert client.get("/api/queue").json()["running_encoding_tasks"] == 2


def test_native_limit_changes_stop_newest_and_resume_oldest_without_restarting(client, native_encodes):
    from tests.test_encoding_pause import process_state, wait_for

    ids, roots = native_encodes
    pids = [int((root / "pid").read_text()) for root in roots]
    client.patch("/api/queue", json={"max_encoding_tasks": 1})
    wait_for(lambda: all(state(client, ident)["paused_at"] for ident in ids[1:]))
    wait_for(lambda: all(process_state(pid) == "T" for pid in pids[1:]))
    assert process_state(pids[0]) != "T"
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    wait_for(lambda: not state(client, ids[1])["paused_at"])
    assert state(client, ids[2])["paused_at"] and process_state(pids[2]) == "T"
    client.patch("/api/queue", json={"max_encoding_tasks": 3})
    wait_for(lambda: not state(client, ids[2])["paused_at"])
    assert [int((root / "pid").read_text()) for root in roots] == pids
