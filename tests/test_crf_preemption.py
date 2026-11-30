import threading

import pytest

from shared.db import session
from shared.models import Task
from tests.test_encoding_pause import process_state, wait_for
from tests.test_encoding_queue_limits import (
    acknowledge_pauses,
    running_encodes,
    schedule,
    state,
)
from tests.test_encoding_queue_limits import native_encodes as native_encodes
from tests.test_queue_pools import offered, tasks_for


def test_crf_precedes_manual_encoding_priority_and_held_crf_is_skipped(client, environment):
    ids = tasks_for(client, environment, ["encode", "crf_analysis", "crf_analysis", "encode"])
    assert client.put("/api/queue/order", json={"task_ids": ids}).status_code == 200
    assert offered() == [ids[1]]
    client.patch(f"/api/queue/tasks/{ids[1]}", json={"held": True})
    assert offered() == [ids[2]]
    client.patch(f"/api/queue/tasks/{ids[2]}", json={"held": True})
    assert offered() == [ids[0]]


def test_preemption_waits_for_acknowledgment_and_resumes_after_crf(client, environment):
    ids = running_encodes(client, environment, 2)
    crf = tasks_for(client, environment, ["crf_analysis"])[0]
    schedule()
    assert not state(client, ids[0])["pause_requested"]
    assert state(client, ids[1])["pause_requested"]
    assert offered() == []
    schedule()
    assert not state(client, ids[0])["pause_requested"], "Polling must not cascade pauses"
    acknowledge_pauses(ids[1:])
    schedule()
    assert offered() == [crf]
    with session() as db:
        db.get(Task, crf).status = "RUNNING"
        db.commit()
    schedule()
    assert state(client, ids[1])["pause_requested"]
    assert client.post(f"/api/tasks/{ids[1]}/resume", json={}).json()["pause_requested"]
    with session() as db:
        db.get(Task, crf).status = "SUCCEEDED"
        db.commit()
    schedule()
    assert not state(client, ids[1])["pause_requested"]


def test_crf_precedes_waiting_resumes_but_preserves_manual_pauses(client, environment):
    ids = running_encodes(client, environment, 3)
    client.post(f"/api/tasks/{ids[0]}/pause", json={})
    acknowledge_pauses(ids[:1])
    client.patch("/api/queue", json={"max_encoding_tasks": 1})
    acknowledge_pauses(ids[2:])
    crf = tasks_for(client, environment, ["crf_analysis"])[0]
    schedule()
    acknowledge_pauses(ids[1:2])
    assert offered() == [crf]
    with session() as db:
        db.get(Task, crf).status = "CANCELLED"
        db.commit()
    client.patch("/api/queue", json={"max_encoding_tasks": 3})
    assert state(client, ids[0])["pause_requested"]
    assert all(not state(client, ident)["pause_requested"] for ident in ids[1:])


def test_queue_pause_and_crf_holds_do_not_preempt_encodes(client, environment):
    ids = running_encodes(client, environment, 1)
    client.patch("/api/queue", json={"paused": True})
    crf = tasks_for(client, environment, ["crf_analysis"])[0]
    schedule()
    assert not state(client, ids[0])["pause_requested"]
    client.patch(f"/api/queue/tasks/{crf}", json={"held": True})
    client.patch("/api/queue", json={"paused": False})
    schedule()
    assert not state(client, ids[0])["pause_requested"]


def test_legacy_crf_limit_is_a_shared_alias_and_conflicting_updates_are_atomic(client):
    result = client.patch("/api/queue", json={"max_crf_tasks": 2}).json()
    assert result["max_encoding_tasks"] == result["max_crf_tasks"] == 2
    assert result["effective_encoding_limit"] == result["effective_crf_limit"] == 2
    assert client.patch("/api/queue", json={"max_encoding_tasks": 3, "max_crf_tasks": 1}).status_code == 409
    assert client.get("/api/queue").json()["max_encoding_tasks"] == 2


@pytest.mark.parametrize("crf_count", [1, 2])
def test_native_crf_preempts_at_global_capacity_and_encodes_resume_without_restart(
    client, environment, native_encodes, monkeypatch, crf_count
):
    from worker.pipeline.stages import HANDLERS
    from worker.tasks import execute

    ids, roots = native_encodes
    environment.worker_capacity = 3
    pids = [int((root / "pid").read_text()) for root in roots]
    tasks_for(client, environment, ["analyze"])
    assert offered() == [], "Other tasks cannot borrow retained worker processes"
    crfs = tasks_for(client, environment, ["crf_analysis"] * crf_count)
    finish = threading.Event()
    started = {ident: threading.Event() for ident in crfs}

    def work(ctx):
        started[ctx.task_id].set()
        assert finish.wait(15)

    monkeypatch.setitem(HANDLERS, "crf_analysis", work)
    threads = []
    try:
        schedule()
        paused = ids[-crf_count:]
        wait_for(lambda: all(state(client, ident)["paused_at"] for ident in paused))
        assert all(process_state(pid) == "T" for pid in pids[-crf_count:])
        assert all(not state(client, ident)["pause_requested"] for ident in ids[:-crf_count])
        # All original workers are retained, but CRF can replace their active slots.
        assert offered() == crfs
        for ident in crfs:
            thread = threading.Thread(target=execute, args=(ident,), daemon=True)
            threads.append(thread)
            thread.start()
        assert all(started[ident].wait(5) for ident in crfs)
        snapshot = client.get("/api/queue").json()
        assert snapshot["running_encoding_tasks"] + snapshot["running_crf_tasks"] == 3
        assert snapshot["paused_encoding_tasks"] == crf_count
        assert len(snapshot["running"]) == 3 + crf_count
        assert offered() == []
        finish.set()
        for thread in threads:
            thread.join(8)
            assert not thread.is_alive()
        wait_for(lambda: all(not state(client, ident)["paused_at"] for ident in paused))
        assert [int((root / "pid").read_text()) for root in roots] == pids
        assert all(process_state(pid) != "T" for pid in pids)
    finally:
        finish.set()
        for thread in threads:
            thread.join(8)
