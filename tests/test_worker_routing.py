import threading
from types import SimpleNamespace

from shared.db import session
from shared.models import MovieJob, Task
from tests.test_queue_pools import tasks_for
from worker.tasks import dispatch, execute


def test_encoding_and_crf_share_queue_separate_from_other(client, environment, monkeypatch):
    ids = tasks_for(client, environment, ["encode", "crf_analysis", "analyze"])
    client.patch("/api/queue", json={"max_encoding_tasks": 2})
    sent = {}
    monkeypatch.setattr(execute, "apply_async", lambda **kw: sent.update({kw["args"][0]: kw["queue"]}))
    dispatch()
    assert {task_id: sent[task_id] for task_id in ids} == {
        ids[0]: "bdrip.encoding",
        ids[1]: "bdrip.encoding",
        ids[2]: "bdrip.other",
    }
    assert all(value == "bdrip.other" for task_id, value in sent.items() if task_id not in ids)


def test_wrong_worker_cannot_claim_even_a_direct_or_legacy_delivery(client, environment, monkeypatch):
    from worker.pipeline.stages import HANDLERS

    ids = tasks_for(client, environment, ["encode", "analyze", "crf_analysis"])
    calls = []
    for kind in ("encode", "analyze", "crf_analysis"):
        monkeypatch.setitem(HANDLERS, kind, lambda ctx: calls.append(ctx.task_id))
    environment.worker_pool = "other"
    execute(ids[0])
    execute(ids[2])
    assert not calls
    with session() as db:
        assert db.get(Task, ids[0]).status == "QUEUED"
        assert db.get(Task, ids[0]).run_token is None
    environment.worker_pool = "encoding"
    execute(ids[1])
    assert not calls
    execute(ids[2])
    execute(ids[0])
    assert calls == [ids[2], ids[0]]
    with session() as db:
        assert db.get(Task, ids[0]).status == "SUCCEEDED"
        assert db.get(MovieJob, db.get(Task, ids[1]).job_id).state == "ANALYZING_SOURCE"


def test_legacy_delivery_is_relayed_to_encoder_without_claiming_it(client, environment, monkeypatch):
    ids = tasks_for(client, environment, ["encode"])
    environment.worker_pool = "other"
    sent = []
    monkeypatch.setattr(execute, "apply_async", lambda **kw: sent.append(kw))
    execute.push_request(delivery_info={"routing_key": "celery"})
    try:
        execute(ids[0])
    finally:
        execute.pop_request()
    assert sent == [{"args": [ids[0]], "task_id": ids[0], "queue": "bdrip.encoding"}]
    with session() as db:
        task = db.get(Task, ids[0])
        assert task.status == "QUEUED" and task.run_token is None and task.dispatched_at


def test_legacy_crf_delivery_is_claimed_by_shared_encoder(client, environment, monkeypatch):
    from worker.pipeline.stages import HANDLERS

    task_id = tasks_for(client, environment, ["crf_analysis"])[0]
    calls = []
    monkeypatch.setitem(HANDLERS, "crf_analysis", lambda ctx: calls.append(ctx.task_id))
    environment.worker_pool = "encoding"
    execute.push_request(delivery_info={"routing_key": "bdrip.crf"})
    try:
        execute(task_id)
    finally:
        execute.pop_request()
    assert calls == [task_id]
    with session() as db:
        assert db.get(Task, task_id).status == "SUCCEEDED"


def test_blocked_output_cleanup_does_not_delay_recurring_dispatch(environment, monkeypatch):
    from worker import job_cleanup, output_backups, tasks

    blocked, release, dispatched = threading.Event(), threading.Event(), threading.Event()
    active = []

    def block_cleanup():
        blocked.set()
        release.wait()

    def dispatch_tick():
        if blocked.is_set() and not release.is_set():
            active.append("dispatch")
            if len(active) == 2:
                dispatched.set()

    # Accelerate only this worker's poll and allow its two real threads to
    # finish before the test restores their dependencies.
    def wait(_seconds):
        return release.wait(0.005)

    threads = []

    def start_thread(**kwargs):
        thread = threading.Thread(**kwargs)
        threads.append(thread)
        return thread

    monkeypatch.setattr(tasks, "dispatch", dispatch_tick)
    monkeypatch.setattr(job_cleanup, "cleanup_deleted_jobs", lambda: None)
    monkeypatch.setattr(output_backups, "cleanup_replaced_videos", block_cleanup)
    monkeypatch.setattr(output_backups, "cleanup_expired_outputs", lambda: None)
    monkeypatch.setattr(
        tasks, "threading", SimpleNamespace(Event=lambda: SimpleNamespace(wait=wait), Thread=start_thread)
    )
    for pool in ("encoding", "crf"):
        environment.worker_pool = pool
        tasks.ready()
        assert not threads
    environment.worker_pool = "other"
    try:
        tasks.ready()
        assert blocked.wait(2) and dispatched.wait(2)
        assert len(threads) == 2
    finally:
        release.set()
        for thread in threads:
            thread.join(2)
            assert not thread.is_alive()
