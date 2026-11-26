import pytest
from sqlalchemy import select

from backend.app.release_defaults import start_approved_releases
from backend.app.screenshot_sharing import apply_shared_best
from backend.app.services import advance
from shared.db import session
from shared.models import MovieJob, Screenshot, Task
from tests.conftest import gate
from tests.test_release import ready_release as release_fixture
from tests.test_source_sharing import DETAILS, peer

ready_release = release_fixture


def gallery(client, job):
    return client.get(f"/api/jobs/{job}/screenshots").json()


def populate(job_id, entries):
    gate(job_id, "WAITING_FOR_SCREENSHOT_SELECTION")
    with session() as db:
        for candidate_id, frame in entries:
            db.add(
                Screenshot(
                    job_id=job_id,
                    candidate_id=candidate_id,
                    shortlisted=True,
                    info={
                        "source_frame_number": frame,
                        "timeline_seconds": frame / 24,
                        "picture_type": "B",
                        "encoded_picture_type": "B",
                        "b_frames_verified": True,
                        "recommendation_rank": None,
                    },
                )
            )
        db.commit()


def best(data):
    return [s["candidate_id"] for s in data["items"] if s["info"].get("recommendation_rank")]


def test_best_shares_by_frame_not_local_id_and_preserves_final_picks(client, new_job):
    a, b = new_job["id"], peer(client)["id"]
    populate(a, [(1, 100), (2, 200)])
    populate(b, [(50, 100), (1, 200)])
    with session() as db:
        shot = db.scalar(select(Screenshot).where(Screenshot.job_id == b, Screenshot.candidate_id == 50))
        shot.selected = True
        db.commit()
    response = client.patch(
        f"/api/jobs/{a}/screenshots/best", json={"candidate_ids": [1], "shared_revision": 0}
    )
    assert response.status_code == 200, response.text
    assert best(gallery(client, b)) == [50]
    assert gallery(client, b)["final"] == 1
    assert (
        client.patch(
            f"/api/jobs/{b}/screenshots/best", json={"candidate_ids": [1], "shared_revision": 1}
        ).status_code
        == 200
    )
    assert best(gallery(client, a)) == [2]
    assert gallery(client, b)["final"] == 1
    stale = client.patch(f"/api/jobs/{a}/screenshots/best", json={"candidate_ids": [1], "shared_revision": 1})
    assert stale.status_code == 409


def test_absent_frames_survive_other_encode_edits_and_late_import(client, new_job):
    a, b = new_job["id"], peer(client)["id"]
    populate(a, [(1, 100), (2, 200)])
    populate(b, [(10, 200)])
    assert client.patch(f"/api/jobs/{a}/screenshots/best", json={"candidate_ids": [1]}).status_code == 200
    assert gallery(client, b)["shared_best"]["unavailable"] == 1
    assert client.patch(f"/api/jobs/{b}/screenshots/best", json={"candidate_ids": [10]}).status_code == 200
    assert best(gallery(client, a)) == [1, 2]
    later = peer(client)["id"]
    populate(later, [(30, 100), (31, 200)])
    with session() as db:
        apply_shared_best(db, db.get(MovieJob, later))
        db.commit()
    assert best(gallery(client, later)) == [30, 31]
    assert client.patch(f"/api/jobs/{a}/screenshots/best", json={"candidate_ids": []}).status_code == 200
    assert not best(gallery(client, b)) and not best(gallery(client, later))


def make_ready(job_id, env):
    gate(job_id, "WAITING_FOR_RELEASE_DETAILS")
    workspace = env.workspace_root / job_id
    for name in ("src.png", "encode.png"):
        (workspace / name).write_bytes(b"picture")
    path = env.completed_root / job_id / "video.mkv"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"video")
    with session() as db:
        job = db.get(MovieJob, job_id)
        job.analysis = {
            **job.analysis,
            "final_path": f"{job_id}/video.mkv",
            "screenshot_selection": {"count": 1},
        }
        db.add(
            Screenshot(
                job_id=job_id,
                candidate_id=1,
                selected=True,
                shortlisted=True,
                info={
                    "source_frame_number": 100,
                    "b_frames_verified": True,
                    "picture_type": "B",
                    "encoded_picture_type": "B",
                    "comparisons": {"src": "src.png", "encode": "encode.png"},
                },
            )
        )
        db.commit()


def test_release_approval_starts_ready_siblings_and_future_render_once(client, ready_release, environment):  # noqa: F811
    a, b, later = ready_release, peer(client)["id"], peer(client)["id"]
    make_ready(b, environment)
    assert client.patch(f"/api/jobs/{a}/release", json=DETAILS).status_code == 200
    assert client.get(f"/api/jobs/{b}").json()["state"] == "WAITING_FOR_RELEASE_DETAILS"
    response = client.post(f"/api/jobs/{a}/release", json=DETAILS)
    assert response.status_code == 202, response.text
    other = client.get(f"/api/jobs/{b}").json()
    assert other["state"] == "GENERATING_RELEASE"
    assert other["analysis"]["shared_release_details"]["approved"]
    assert len([t for t in other["tasks"] if t["type"] == "generate_release"]) == 1
    assert client.get(f"/api/jobs/{later}").json()["state"] == "ANALYZING_SOURCE"
    make_ready(later, environment)
    with session() as db:
        job = db.get(MovieJob, later)
        job.state = "SCREENSHOT_RENDERING"
        advance(db, job)
        start_approved_releases(db)
        db.commit()
        assert job.state == "GENERATING_RELEASE"
        assert (
            len(list(db.scalars(select(Task).where(Task.job_id == later, Task.type == "generate_release"))))
            == 1
        )


def test_changing_draft_revokes_approval_and_running_snapshot_stays_frozen(
    client, ready_release, environment
):  # noqa: F811
    a, b = ready_release, peer(client)["id"]
    assert client.post(f"/api/jobs/{a}/release", json=DETAILS).status_code == 202
    changed = {**DETAILS, "chinese_name": "新的名字"}
    assert client.patch(f"/api/jobs/{b}/release", json=changed).status_code == 200
    assert client.get(f"/api/jobs/{a}").json()["analysis"]["shared_release_details"]["approved"] is False
    make_ready(b, environment)
    with session() as db:
        start_approved_releases(db)
        db.commit()
        assert db.get(MovieJob, b).state == "WAITING_FOR_RELEASE_DETAILS"
        assert db.get(MovieJob, a).analysis["release_details"] == DETAILS


def test_approval_does_not_bypass_missing_screenshots_or_failed_release(client, ready_release):  # noqa: F811
    b = peer(client)["id"]
    gate(b, "WAITING_FOR_RELEASE_DETAILS")
    assert client.post(f"/api/jobs/{ready_release}/release", json=DETAILS).status_code == 202
    assert client.get(f"/api/jobs/{b}").json()["state"] == "WAITING_FOR_RELEASE_DETAILS"
    with session() as db:
        task = db.scalar(select(Task).where(Task.job_id == ready_release, Task.type == "generate_release"))
        task.status = "FAILED"
        start_approved_releases(db)
        db.commit()
        assert (
            len(
                list(
                    db.scalars(
                        select(Task).where(Task.job_id == ready_release, Task.type == "generate_release")
                    )
                )
            )
            == 1
        )


@pytest.mark.parametrize("human_choices,expected", [([1], [10]), ([], [])])
def test_legacy_best_uses_latest_human_edit_once(client, new_job, human_choices, expected):
    from backend.app.screenshot_sharing import seed_existing_best
    from shared.models import Event

    a, b = new_job["id"], peer(client)["id"]
    populate(a, [(1, 100), (2, 200)])
    populate(b, [(10, 100), (20, 200)])
    with session() as db:
        # An agent review after the human edit must not replace its recorded choices.
        row = db.scalar(select(Screenshot).where(Screenshot.job_id == a, Screenshot.candidate_id == 2))
        row.info = {**row.info, "recommendation_rank": 1}
        db.add(Event(job_id=a, type="screenshot_best_updated", data={"candidate_ids": human_choices}))
        db.flush()
        seed_existing_best(db)
        db.commit()
        seed_existing_best(db)
        db.commit()
    assert best(gallery(client, b)) == expected
    assert gallery(client, b)["shared_best"]["revision"] == 1


def test_legacy_approval_only_from_successful_matching_release(client, ready_release):  # noqa: F811
    from backend.app.release_defaults import seed_existing_approvals
    from backend.app.track_choices import source_key
    from shared.models import SourceReleaseDetails

    a = ready_release
    assert client.post(f"/api/jobs/{a}/release", json=DETAILS).status_code == 202
    with session() as db:
        job = db.get(MovieJob, a)
        task = db.scalar(select(Task).where(Task.job_id == a, Task.type == "generate_release"))
        task.status = "SUCCEEDED"
        job.analysis = {**job.analysis, "release_result": {"task_id": task.id}}
        record = db.get(SourceReleaseDetails, source_key(job))
        record.data = {k: v for k, v in record.data.items() if not k.startswith("approv")}
        seed_existing_approvals(db)
        assert record.data["approved_revision"] == record.revision
        record.data = {**record.data, "approved_revision": None}
        seed_existing_approvals(db)
        assert record.data["approved_revision"] is None


def test_release_can_start_while_quality_runs(client, ready_release):
    with session() as db:
        db.add(
            Task(
                job_id=ready_release,
                type="measure_quality",
                lane="quality",
                stage="MEASURING_QUALITY",
                status="RUNNING",
            )
        )
        db.commit()
    response = client.post(f"/api/jobs/{ready_release}/release", json=DETAILS)
    assert response.status_code == 202, response.text


def test_screenshot_refresh_can_start_while_quality_runs(client, new_job):
    populate(new_job["id"], [(1, 100)])
    with session() as db:
        db.add(
            Task(
                job_id=new_job["id"],
                type="measure_quality",
                lane="quality",
                stage="MEASURING_QUALITY",
                status="RUNNING",
            )
        )
        db.commit()
    response = client.post(f"/api/jobs/{new_job['id']}/screenshots/review", json={})
    assert response.status_code == 202, response.text


def test_first_human_best_edit_does_not_merge_unaccepted_agent_suggestions(client, new_job):
    a, b = new_job["id"], peer(client)["id"]
    populate(a, [(1, 100)])
    populate(b, [(10, 200)])
    with session() as db:
        row = db.scalar(select(Screenshot).where(Screenshot.job_id == b))
        row.info = {**row.info, "recommendation_rank": 1}
        db.commit()
    assert client.patch(f"/api/jobs/{a}/screenshots/best", json={"candidate_ids": [1]}).status_code == 200
    assert not best(gallery(client, b))
    assert gallery(client, b)["shared_best"]["total"] == 1
