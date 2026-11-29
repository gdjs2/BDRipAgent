import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app import queue
from shared.db import session
from shared.models import MovieJob, Task
from tests.test_release_exports import context, outputs
from worker.pipeline.artifact_archives import build_archive, ensure_archives
from worker.pipeline.release_exports import publish, release_paths
from worker.runtime import Interrupted
from worker.tasks import execute


def test_archives_have_one_slot_independent_of_release_generation(client, environment):
    from tests.test_queue_pools import offered, tasks_for

    assert client.patch("/api/system/settings", json={"generate_artifact_archives": True}).status_code == 200
    release, analysis = tasks_for(client, environment, ["generate_release", "analyze"])
    archives = []
    for index in range(2):
        ident = client.post(
            "/api/jobs", json={"source_path": "Pools.mkv", "title": f"Archive {index}", "year": 2026}
        ).json()["id"]
        with session() as db:
            job = db.get(MovieJob, ident)
            job.state = "COMPLETE"
            for task in db.scalars(select(Task).where(Task.job_id == ident)):
                task.status = "SUCCEEDED"
            db.flush()
            archive = Task(
                job_id=ident, type="archive_artifacts", stage="ARCHIVING_ARTIFACTS", lane="artifacts"
            )
            db.add(archive)
            db.flush()
            archives.append(archive.id)
            db.commit()
    assert client.patch("/api/queue", json={"max_other_tasks": 4}).status_code == 200
    assert offered() == [release, analysis, archives[0]]
    with session() as db:
        db.get(Task, release).status = "RUNNING"
        db.get(Task, archives[0]).status = "RUNNING"
        db.commit()
    assert offered() == [analysis]
    with session() as db:
        db.get(Task, archives[0]).status = "SUCCEEDED"
        db.commit()
    assert offered() == [analysis, archives[1]]


def bundle(settings):
    ctx = context(settings)
    exported = publish(ctx, outputs(ctx))
    relative = release_paths(exported, settings.artifacts_root)["bundle_path"]
    return ctx, exported, relative


def test_prepared_zip_contains_entire_art_directory_and_reuses_completed_archive(environment):
    ctx, items, relative = bundle(environment)
    result = build_archive(ctx, relative)
    archive = Path(result["path"])
    with zipfile.ZipFile(archive) as zipped:
        assert len(zipped.infolist()) == 6
        assert all(item.extract_version >= 45 for item in zipped.infolist())
        assert zipped.testzip() is None
        for item in items:
            source = Path(item["path"])
            name = str(source.relative_to(environment.artifacts_root))
            assert zipped.read(name) == source.read_bytes()
            assert zipped.getinfo(name).compress_type == (
                zipfile.ZIP_STORED if source.suffix == ".mkv" else zipfile.ZIP_DEFLATED
            )
        assert json.loads(zipped.comment)["job_id"] == ctx.job.id
    before = archive.stat().st_mtime_ns
    assert build_archive(ctx, relative) == result
    assert archive.stat().st_mtime_ns == before


def test_cancelled_archiving_leaves_originals_and_no_partial_download(environment):
    ctx, items, relative = bundle(environment)
    calls = [0]

    def check():
        calls[0] += 1
        if calls[0] == 3:
            raise Interrupted("Cancelled")

    ctx.check = check
    with pytest.raises(Interrupted):
        build_archive(ctx, relative)
    assert all(Path(item["path"]).is_file() for item in items)
    assert not list(environment.artifacts_root.rglob("*.zip"))
    assert not list(environment.artifacts_root.rglob("*.tmp"))


def test_archiving_rejects_symlinks_unowned_folders_and_insufficient_space(
    environment, tmp_path, monkeypatch
):
    ctx, items, relative = bundle(environment)
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    link = environment.artifacts_root / relative / "linked.txt"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        build_archive(ctx, relative)
    link.unlink()
    from worker.pipeline import artifact_archives

    monkeypatch.setattr(artifact_archives.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(ValueError, match="free"):
        build_archive(ctx, relative)
    owner = environment.artifacts_root / ".owners" / f"{ctx.job.id}.json"
    owner.write_text(json.dumps({"job_id": "another job", "bundle": relative}))
    with pytest.raises(ValueError, match="belong"):
        build_archive(ctx, relative)
    assert outside.read_text() == "private"


def test_existing_release_archives_queue_proactively_download_and_retry(
    client, new_job, environment, monkeypatch
):
    assert client.patch("/api/system/settings", json={"generate_artifact_archives": True}).status_code == 200
    ctx = context(environment)
    staged = outputs(ctx)
    ctx.job.id = new_job["id"]
    for item in staged:
        target = environment.workspace_root / ctx.job.id / Path(item["path"]).name
        Path(item["path"]).replace(target)
        item["path"] = str(target)
    items = publish(ctx, staged)
    paths = release_paths(items, environment.artifacts_root)
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.state = "COMPLETE"
        job.release_name = ctx.job.release_name
        job.analysis = {
            "release_result": {
                **paths,
                "artifacts": [
                    {**item, "path": str(Path(item["path"]).relative_to(environment.artifacts_root))}
                    for item in items
                ],
            }
        }
        for task in db.scalars(select(Task).where(Task.job_id == job.id)):
            task.status = "SUCCEEDED"
        queue.settings(db, lock=True)
        ensure_archives(db)
        db.commit()
    with session() as db:
        queue.settings(db, lock=True)
        ensure_archives(db)
        db.commit()
        tasks = list(db.scalars(select(Task).where(Task.type == "archive_artifacts")))
        assert len(tasks) == 1 and tasks[0].lane == "artifacts"
        task_id = tasks[0].id
    from worker.pipeline import artifact_archives

    real = artifact_archives.shutil.disk_usage
    monkeypatch.setattr(artifact_archives.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    execute(task_id)
    with session() as db:
        assert db.get(Task, task_id).status == "FAILED"
        queue.settings(db, lock=True)
        ensure_archives(db)
        db.commit()
        assert len(list(db.scalars(select(Task).where(Task.type == "archive_artifacts")))) == 1
    monkeypatch.setattr(artifact_archives.shutil, "disk_usage", real)
    retry = client.post(f"/api/tasks/{task_id}/retry", json={})
    assert retry.status_code == 202, retry.text
    execute(retry.json()["id"])
    current = client.get(f"/api/jobs/{new_job['id']}").json()
    assert current["state"] == "COMPLETE"
    archive = next(a for a in current["artifacts"] if a["artifact_type"] == "RELEASE_ARCHIVE")
    url = f"/api/artifacts/{archive['id']}"
    download = client.get(url)
    assert download.status_code == 200 and "attachment" in download.headers["content-disposition"]
    partial = client.get(url, headers={"Range": "bytes=0-9"})
    assert partial.status_code == 206 and len(partial.content) == 10
    client.headers.clear()
    assert client.get(url).status_code == 401
