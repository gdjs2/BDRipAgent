import logging
import socket
import threading
import time
import traceback
from datetime import timedelta
from uuid import uuid4

from celery import Celery
from celery.signals import worker_process_init, worker_ready
from sqlalchemy import select

from backend.app import queue
from backend.app.services import advance, event, get_job, manifest, reconcile, task_is_current
from backend.app.track_choices import apply_shared_choices
from shared.config import get_settings
from shared.db import session
from shared.models import MovieJob, Task, now
from worker.pipeline.validation import ValidationFailure, current_validation
from worker.runtime import Interrupted, TaskContext

celery = Celery("bdripagent", broker=get_settings().redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 604800},
    task_default_queue="bdrip.other",
)


@worker_process_init.connect
def reset_database_pool(**kwargs):
    # Autoscaling forks after the dispatch thread has opened DB connections.
    # Child processes must never share the parent's PostgreSQL connections.
    from shared.db import engine

    if engine.cache_info().currsize:
        engine().dispose(close=False)


@celery.task(name="worker.dispatch")
def dispatch():
    with session() as db:
        reconcile(db)
        from backend.app.screenshot_sharing import ensure_shared_screenshots

        ensure_shared_screenshots(db)
        from worker.pipeline.artifact_archives import ensure_archives

        ensure_archives(db)
        config = queue.settings(db, lock=True)
        queue.rebalance_encodings(db, config)
        tasks = queue.available(db, config)
        for task in tasks:
            # Re-delivery is safe: claim under DB lock before executing anything.
            if task.dispatched_at and task.dispatched_at.replace(tzinfo=now().tzinfo) > now() - timedelta(
                seconds=60
            ):
                continue
            execute.apply_async(args=[task.id], task_id=task.id, queue=f"bdrip.{queue.task_pool(task)}")
            task.dispatched_at = now()
        db.commit()


def run_periodically(action, wait):
    while True:
        try:
            action()
        except Exception:
            logging.getLogger(__name__).exception("Periodic worker action %s failed; will retry", action)
        if wait(10):
            return


@worker_ready.connect
def ready(**kwargs):
    if get_settings().worker_pool in ("encoding", "crf"):
        return  # The general worker owns dispatch; specialized workers only execute their queue.

    last_cleanup = 0

    def maintain_outputs():
        nonlocal last_cleanup
        from worker.job_cleanup import cleanup_deleted_jobs
        from worker.output_backups import cleanup_expired_outputs, cleanup_replaced_videos

        cleanup_deleted_jobs()
        cleanup_replaced_videos()
        if time.monotonic() - last_cleanup >= 3600:
            cleanup_expired_outputs()
            last_cleanup = time.monotonic()

    # Run one serial loop per responsibility in the general worker parent.
    # A slow filesystem cleanup must not delay queue dispatch or stale-lease recovery.
    wait = threading.Event().wait
    for name, action in (("database-outbox", dispatch), ("output-maintenance", maintain_outputs)):
        threading.Thread(target=run_periodically, args=(action, wait), name=name, daemon=True).start()


@celery.task(name="worker.execute")
def execute(task_id):
    from worker.pipeline.stages import HANDLERS

    token = str(uuid4())
    with session() as db:
        # All workers serialize admission through the singleton row. Recheck
        # eligibility here: broker messages can arrive after pause/hold/reorder.
        config = queue.settings(db, lock=True)
        task = db.get(Task, task_id)
        if not task:
            return
        pool = get_settings().worker_pool
        if pool == "crf":
            pool = "encoding"  # Compatibility for an existing worker configuration.
        if pool != "all" and pool != queue.task_pool(task):
            # Fence incorrect/legacy deliveries before claiming a lease.
            delivery = execute.request.delivery_info or {}
            if task.status == "QUEUED" and delivery.get("routing_key") == "celery":
                # During a legacy worker drain, relay its old default-queue
                # deliveries to the dedicated encoder without taking a lease.
                execute.apply_async(args=[task.id], task_id=task.id, queue=f"bdrip.{queue.task_pool(task)}")
                task.dispatched_at = now()
            else:
                task.dispatched_at = None
            db.commit()
            return
        job = db.scalar(
            select(MovieJob)
            .where(MovieJob.id == task.job_id, MovieJob.deleted_at.is_(None))
            .with_for_update(key_share=True)
        )
        db.refresh(task)
        if not job or task.status != "QUEUED" or not task_is_current(job, task):
            return
        queue.rebalance_encodings(db, config)
        if task.id not in {t.id for t in queue.available(db, config)}:
            task.dispatched_at = None
            db.commit()
            return
        task.status, task.run_token = "RUNNING", token
        task.worker_id = socket.gethostname()
        task.started_at = task.heartbeat_at = now()
        kind = task.type
        event(db, job.id, "task_started", task_id=task.id)
        db.commit()
    context = None
    try:
        context = TaskContext(task_id, token)
        if kind in {
            "name_release",
            "review_tracks",
            "discover_subtitles",
            "review_uploaded_subtitle",
            "review_uploaded_audio",
            "select_screenshots",
            "prepare_tracks",
            "mux",
        }:
            from shared.agent_prompts import task_prompts

            task_prompts(context)
        result = HANDLERS[kind](context)
        context.check()
        with session() as db:
            if kind == "review_uploaded_audio":
                queue.settings(db, lock=True)
            job = get_job(db, context.job.id, lock=True)
            task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
            if (
                task.run_token != token
                or task.status != "RUNNING"
                or task.cancel_requested
                or (kind in {"validate", "mux"} and not task_is_current(job, task))
            ):
                raise Interrupted("Task lost its lease before completion")
            if result:
                result(db, job)
            if task.type in {"select_screenshots", "sync_screenshots", "capture_screenshot"}:
                from backend.app.screenshot_sharing import apply_shared_best

                apply_shared_best(db, job)
            task.status, task.progress, task.exit_code = "SUCCEEDED", 100, 0
            task.finished_at = now()
            task.can_pause, task.pause_requested, task.paused_at = False, False, None
            task.resume_requested_at = None
            event(db, job.id, "task_completed", task_id=task_id)
            db.flush()  # Release unique active-task slot before creating the next task.
            if task.type == "review_tracks":
                from backend.app.subtitle_discovery import ensure_discovery

                ensure_discovery(db, job)
            if task.type == "validate" and job.validation.get("valid"):
                from backend.app.video_quality import request as request_quality

                request_quality(db, job)
            if task.lane == "pipeline":
                advance(db, job)
            elif (
                task.lane != "metadata"
                and apply_shared_choices(db, job)
                and job.state == "WAITING_FOR_TRACK_SELECTION"
            ):
                advance(db, job)
            db.commit()
            manifest(db, job)
    except Exception as error:
        if context:
            context.log(traceback.format_exc())
        with session() as db:
            # Match completion's job -> task lock order. A failed media check is
            # diagnostic evidence only for the current, uncancelled attempt.
            failed_job = None
            if isinstance(error, ValidationFailure):
                try:
                    failed_job = get_job(db, context.job.id, lock=True)
                except LookupError:
                    pass  # The removed job no longer accepts validation reports.
            task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
            if task and task.run_token == token and task.status == "RUNNING":
                if (
                    failed_job is not None
                    and not task.cancel_requested
                    and task_is_current(failed_job, task)
                    and current_validation(context, failed_job, error.report)
                ):
                    failed_job.validation = error.report
                task.status = "CANCELLED" if task.cancel_requested else "FAILED"
                task.error_message = str(error)
                task.exit_code = getattr(error, "exit_code", None)
                task.finished_at = now()
                task.can_pause, task.pause_requested, task.paused_at = False, False, None
                task.resume_requested_at = None
                event(db, task.job_id, "task_failed", task_id=task.id, error=str(error))
                db.commit()
    finally:
        if context:
            try:
                context.artifact(context.log_path, "LOG")
            except Exception:
                pass  # Logs remain addressable through the task even if artifact registration fails.
            context.close()
        if context and kind in ("validate", "mux", "generate_release"):
            try:
                from worker.output_backups import cleanup_replaced_videos

                cleanup_replaced_videos()
            except Exception:
                logging.getLogger(__name__).exception("Output cleanup will retry in the dispatch loop")
