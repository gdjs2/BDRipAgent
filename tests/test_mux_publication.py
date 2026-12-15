"""Real tiny muxes; force interruptions at the boundary between inspection and publication."""

import errno
import json
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from shared.db import session
from shared.models import Artifact, Event, MovieJob, Task
from shared.naming import release_name
from tests.test_postgres_review_locks import postgres as disposable_postgres
from tests.test_validation_lifecycle import candidate as native_candidate
from tests.test_validation_lifecycle import run_stage
from worker import tasks
from worker.output_backups import cleanup_replaced_videos
from worker.pipeline import stages
from worker.pipeline.mux_publication import begin_mux, seal_mux
from worker.pipeline.validation import file_stamp, verify_mux_picture

candidate = native_candidate
postgres = disposable_postgres
pytestmark = pytest.mark.skipif(not shutil.which("mkvmerge"), reason="Requires native worker tools")


def previous_mux(candidate, environment):
    ident, path = candidate
    old_task, job = run_stage(ident, "VALIDATING_ENCODE")
    assert old_task.status == "SUCCEEDED", old_task.error_message
    output = environment.completed_root / ident / "previous.mkv"
    output.parent.mkdir(exist_ok=True)
    shutil.copyfile(path, output)
    with session() as db:
        row = db.get(MovieJob, ident)
        relative = str(output.relative_to(environment.completed_root))
        row.analysis = {**row.analysis, "final_path": relative}
        db.add(
            Artifact(
                job_id=ident,
                task_id=old_task.id,
                artifact_type="FINAL_MKV",
                storage="completed",
                path=relative,
                size=output.stat().st_size,
            )
        )
        db.commit()
    return output


def test_rerip_mux_uses_canonical_filename_without_changing_container_title(candidate, environment):
    ident, _ = candidate
    validated, _ = run_stage(ident, "VALIDATING_ENCODE")
    assert validated.status == "SUCCEEDED", validated.error_message
    with session() as db:
        job = db.get(MovieJob, ident)
        job.rerip = True
        job.release_name = release_name(job.title, job.year, "x264", rerip=True)
        db.commit()
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "SUCCEEDED", task.error_message
    path = environment.completed_root / job.analysis["final_path"]
    assert path.name == "Movie.2026.RERIP.1080p.BluRay.x264-WiKi.mkv"
    inspection = json.loads(subprocess.check_output(["mkvmerge", "-J", str(path)]))
    assert inspection["container"]["properties"]["title"] == "Movie (2026)"
    assert_readable(path)


def published(db, ident):
    rows = db.scalars(
        select(Artifact).where(Artifact.job_id == ident, Artifact.artifact_type == "FINAL_MKV")
    ).all()
    events = db.scalars(
        select(Event).where(
            Event.job_id == ident,
            Event.type == "artifact_created",
            Event.data["artifact_type"].as_string() == "FINAL_MKV",
        )
    ).all()
    return rows, events


def assert_readable(path):
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "json",
            str(path),
        ]
    )
    assert int(json.loads(raw)["streams"][0]["nb_read_frames"]) == 12


@pytest.mark.parametrize("fault", ["cancel", "lease", "rollback", "changed candidate"])
def test_interrupted_mux_keeps_last_output_and_retry_publishes_once(
    candidate, environment, client, monkeypatch, fault
):
    ident, _ = candidate
    old = previous_mux(candidate, environment)
    original = old.read_bytes()
    with monkeypatch.context() as hooks:
        if fault == "rollback":
            advance = tasks.advance

            def fail_before_commit(db, job):
                if job.state == "REMUXING":
                    assert len(published(db, ident)[0]) == 2
                    raise RuntimeError("injected rollback after staged publication")
                return advance(db, job)

            hooks.setattr(tasks, "advance", fail_before_commit)
        elif fault == "changed candidate":
            build = stages.build_and_inspect_mux

            def change_after_inspection(ctx, steps, source, video, temporary, final_name, smoke):
                inspected = build(ctx, steps, source, video, temporary, final_name, smoke)
                temporary.write_bytes(b"changed before publication")
                return inspected

            hooks.setattr(stages, "build_and_inspect_mux", change_after_inspection)
        else:
            inspect = stages.inspect_mux

            def interrupt(ctx, *args):
                inspect(ctx, *args)
                with session() as db:
                    task = db.get(Task, ctx.task_id)
                    if fault == "lease":
                        task.run_token, task.status = None, "FAILED"
                    else:
                        task.cancel_requested = True
                    db.commit()

            hooks.setattr(stages, "inspect_mux", interrupt)
        task, job = run_stage(ident, "REMUXING")
    assert task.status in ("FAILED", "CANCELLED")
    assert job.analysis["final_path"] == str(old.relative_to(environment.completed_root))
    assert old.read_bytes() == original
    directory = old.parent / "mux-attempts" / task.id
    if fault == "changed candidate":
        # The stamp never sealed: this unknown file is not safe to reap.
        assert (directory / (job.release_name + ".mkv")).read_bytes() == b"changed before publication"
    else:
        assert not directory.exists()
    with session() as db:
        rows, events = published(db, ident)
        assert len(rows) == 1 and not events
    retried = client.post(f"/api/tasks/{task.id}/retry")
    assert retried.status_code == 202, retried.text
    retry_id = retried.json()["id"]
    tasks.execute.run(retry_id)
    with session() as db:
        rows, events = published(db, ident)
        assert db.get(Task, retry_id).status == "SUCCEEDED", db.get(Task, retry_id).error_message
        assert len(events) == 1 and len(rows) == 1 and rows[0].task_id == retry_id
        assert rows[0].path == db.get(MovieJob, ident).analysis["final_path"]
        assert_readable(environment.completed_root / rows[0].path)


def test_committed_mux_survives_lost_ack_and_restore_accepts_only_same_content(
    candidate, environment, client, monkeypatch
):
    ident, path = candidate
    old = previous_mux(candidate, environment)
    replacement = path.with_suffix(".restored")
    replacement.write_bytes(path.read_bytes())
    replacement.replace(path)

    def lost_ack(*args):
        raise RuntimeError("manifest interrupted after DB commit")

    monkeypatch.setattr(tasks, "manifest", lost_ack)
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "SUCCEEDED", task.error_message
    accepted = environment.completed_root / job.analysis["final_path"]
    assert accepted != old
    assert_readable(accepted)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(path),
            "-c",
            "copy",
            "-t",
            "0.125",
            "-f",
            "matroska",
            str(replacement),
        ],
        check=True,
    )
    replacement.replace(path)
    with session() as db:
        followup = db.scalar(
            select(Task.id).where(Task.job_id == ident, Task.lane == "pipeline", Task.status == "QUEUED")
        )
    assert client.post(f"/api/tasks/{followup}/cancel").is_success
    retry, still = run_stage(ident, "REMUXING")
    assert retry.status == "FAILED" and "validated content" in retry.error_message
    assert still.analysis["final_path"] == job.analysis["final_path"]
    assert_readable(accepted)


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_verify_coded_picture_and_shifted_timeline(tmp_path, codec):
    ctx = SimpleNamespace(check=lambda: None)
    source = tmp_path / "video.mkv"

    def generate(path, color):
        args = [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s=64x48:r=24:d=0.5",
            "-threads",
            "1",
            "-c:v",
            {"h264": "libx264", "hevc": "libx265"}[codec],
        ]
        if codec == "hevc":
            # Include a later CRA picture: mkvmerge repeats VPS/SPS/PPS there,
            # not only at the start of the first packet.
            args += [
                "-x265-params",
                "pools=1:frame-threads=1:log-level=error:keyint=6:min-keyint=6:scenecut=0",
            ]
        subprocess.run([*args, str(path)], check=True, capture_output=True)

    generate(source, "red")
    final = tmp_path / "final.mkv"
    subprocess.run(["mkvmerge", "-q", "-o", str(final), "--sync", "0:125", str(source)], check=True)
    metrics = {"source_first_pts": 0.1254, "encoded_first_pts": 0, "encoded_frames": 12}
    verify_mux_picture(ctx, source, final, {"codec": codec}, metrics)
    with pytest.raises(ValueError, match="timestamps"):
        verify_mux_picture(ctx, source, final, {"codec": codec}, {**metrics, "source_first_pts": 0.121})
    with pytest.raises(ValueError, match="frame count"):
        verify_mux_picture(ctx, source, final, {"codec": codec}, {**metrics, "encoded_frames": 15})
    short = tmp_path / "trimmed.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(source), "-c", "copy", "-frames:v", "4", str(short)], check=True
    )
    with pytest.raises(ValueError, match="bitstream|frame count"):
        verify_mux_picture(ctx, source, short, {"codec": codec}, metrics)
    different = tmp_path / "different.mkv"
    generate(different, "blue")
    with pytest.raises(ValueError, match="bitstream"):
        verify_mux_picture(ctx, source, different, {"codec": codec}, metrics)


@pytest.mark.parametrize(
    "change", ["none", "replace", "unsealed rewrite", "rewrite at capture", "new public", "cleanup crash"]
)
def test_crash_reaper_removes_only_attempt_owned_files(candidate, environment, monkeypatch, change):
    from worker.pipeline import mux_publication

    ident, encoded = candidate
    old = previous_mux(candidate, environment)
    with session() as db:
        job = db.get(MovieJob, ident)
        task = Task(job_id=ident, type="mux", stage="REMUXING", status="FAILED")
        db.add(task)
        db.flush()
        ctx = SimpleNamespace(settings=environment, job=job, task_id=task.id)
        with begin_mux(ctx) as (final, pinned):
            with encoded.open("rb") as original, pinned.open("wb") as output:
                shutil.copyfileobj(original, output)
        if change != "unsealed rewrite":
            seal_mux(ctx, final, file_stamp(final.stat()))
        if change == "replace":
            replacement = final.with_suffix(".new")
            replacement.write_bytes(b"operator replacement")
            replacement.replace(final)
        if change == "unsealed rewrite":
            inode = final.stat().st_ino
            final.write_bytes(b"operator replacement")
            assert final.stat().st_ino == inode
        db.commit()
    unrelated = final.with_name("operator-note.txt")
    unrelated.write_text("keep")
    original_parent = os.open(final.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if change == "rewrite at capture":
            rename = os.rename

            def race(*args, **kwargs):
                before = final.stat()
                final.write_bytes(b"!" * before.st_size)
                os.utime(final, ns=(before.st_atime_ns, before.st_mtime_ns))
                rename(*args, **kwargs)

            monkeypatch.setattr(os, "rename", race)
        if change == "new public":
            (final.parent / "operator.new").write_bytes(b"new arrival")
            matches = mux_publication.captured_matches

            def replace_after_decision(*args):
                matched = matches(*args)
                assert matched
                os.replace("operator.new", final.name, src_dir_fd=original_parent, dst_dir_fd=original_parent)
                return matched

            monkeypatch.setattr(mux_publication, "captured_matches", replace_after_decision)
        elif change == "cleanup crash":

            def fail_after_capture(*args):
                raise OSError("interrupted after leaf claim")

            monkeypatch.setattr(mux_publication, "captured_matches", fail_after_capture)
        cleanup_replaced_videos()
        cleanup_replaced_videos()
    finally:
        os.close(original_parent)
    assert unrelated.read_text() == "keep"
    if change == "none":
        assert not final.exists() and not (final.parent / ".pending.json").exists()
    elif change == "new public":
        assert final.read_bytes() == b"new arrival"
    elif change == "rewrite at capture":
        assert final.read_bytes() == b"!" * encoded.stat().st_size
    elif change == "cleanup crash":
        assert not final.exists()
        (preserved,) = final.parent.glob(".reaping-*/*.mkv")
        assert preserved.read_bytes() == encoded.read_bytes()
    else:
        assert final.read_bytes() == b"operator replacement"
    assert old.is_file()


@pytest.mark.parametrize("abort", [False, True])
def test_postgres_publication_excludes_cleanup(environment, postgres, candidate, monkeypatch, abort):
    ident, _ = candidate
    old = previous_mux(candidate, environment)
    staged, observed = threading.Event(), threading.Event()
    publish = stages.publish_mux

    def pause_during_transaction(ctx, db, *args):
        result = publish(ctx, db, *args)
        staged.set()
        assert observed.wait(15)
        if abort:
            raise RuntimeError("simulated publication rollback")
        return result

    monkeypatch.setattr(stages, "publish_mux", pause_during_transaction)
    with ThreadPoolExecutor(max_workers=1) as runner:
        future = runner.submit(run_stage, ident, "REMUXING")
        try:
            assert staged.wait(15)
            with session() as db:
                rows, events = published(db, ident)
                assert len(rows) == 1 and not events
                assert db.get(MovieJob, ident).analysis["final_path"] == str(
                    old.relative_to(environment.completed_root)
                )
            cleanup_replaced_videos()
            assert old.is_file()
        finally:
            observed.set()
        task, job = future.result(timeout=20)
    with session() as db:
        rows, events = published(db, ident)
        assert len(rows) == 1 and len(events) == int(not abort)
        assert task.status == ("FAILED" if abort else "SUCCEEDED"), task.error_message
        assert job.analysis["final_path"] == rows[0].path
        assert_readable(environment.completed_root / rows[0].path)


@pytest.mark.parametrize("smoke", [True, False])
def test_mux_on_storage_without_hardlinks(candidate, environment, monkeypatch, smoke):
    from shared.models import EncodeConfig

    ident, _ = candidate

    def unsupported(*args, **kwargs):
        raise OSError(errno.EOPNOTSUPP, "simulated storage without hardlinks")

    monkeypatch.setattr(os, "link", unsupported)
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {
            **job.analysis,
            "smoke_test": smoke,
            "encoding_skipped": smoke,
            "smoke_video_track_id": 0,
        }
        config = db.scalar(select(EncodeConfig).where(EncodeConfig.job_id == ident))
        config.data = {**config.data, "execution_mode": "smoke" if smoke else "normal"}
        db.commit()
    task, job = run_stage(ident, "VALIDATING_ENCODE")
    assert task.status == "SUCCEEDED", task.error_message
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "SUCCEEDED", task.error_message
    assert job.validation["valid"] is (None if smoke else True)
    assert bool(job.validation.get("skipped")) is smoke
    with session() as db:
        finals = db.scalars(
            select(Artifact).where(
                Artifact.job_id == ident, Artifact.artifact_type.in_(["SMOKE_TEST_MKV", "FINAL_MKV"])
            )
        ).all()
        assert [row.artifact_type for row in finals] == ["SMOKE_TEST_MKV" if smoke else "FINAL_MKV"]
        assert finals[0].path == job.analysis["final_path"]
    assert_readable(environment.completed_root / job.analysis["final_path"])


def test_matching_stat_metadata_alone_cannot_publish_wrong_bytes(candidate, environment):
    ident, path = candidate
    old = previous_mux(candidate, environment)
    path.write_bytes(b"substituted movie")
    with session() as db:
        job = db.get(MovieJob, ident)
        # A restored/network volume can report a matching stat identity; the SHA
        # from the accepted validation must still be proved at mux time.
        job.validation = {
            **job.validation,
            "encoded_identity": {**job.validation["encoded_identity"], "file_stamp": file_stamp(path.stat())},
        }
        db.commit()
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "FAILED" and "differs from the validated encode" in task.error_message
    assert job.analysis["final_path"] == str(old.relative_to(environment.completed_root))


def test_same_stat_replacement_source_cannot_rebaseline_bound_encode(candidate, environment):
    ident, _ = candidate
    old = previous_mux(candidate, environment)
    source = environment.source_root / "Movie.mkv"
    original = source.stat()
    different = source.with_suffix(".other")
    different.write_bytes(bytes(original.st_size))
    os.utime(different, ns=(original.st_atime_ns, original.st_mtime_ns))
    different.replace(source)
    task, job = run_stage(ident, "REMUXING")
    assert task.status == "FAILED" and "source differs from the accepted validation" in task.error_message
    assert job.analysis["final_path"] == str(old.relative_to(environment.completed_root))
    assert job.validation["source_stamp"] == file_stamp(original)
