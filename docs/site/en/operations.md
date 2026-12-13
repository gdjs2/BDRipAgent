# Operations and troubleshooting

[简体中文](../zh/operations.md)

## Understand the queue

**Queue** has two pool limits: **Maximum encoding + CRF tasks** (default 1) and
**Maximum other tasks** (default 3). `WORKER_CAPACITY` caps total worker capacity
(default 8). Increasing limits shares CPU, memory, and disk bandwidth.

CRF analysis takes priority over waiting final encodes and can temporarily pause
the newest active encodes. Those encodes become eligible to resume automatically
when capacity returns. Manually paused encodes require **Resume encoding**.
Held CRF work and a paused queue do not trigger preemption.

| Action | Effect |
| --- | --- |
| Pause queue | Stops new admissions; running work normally continues |
| Hold task | Keeps that queued task from starting |
| Reorder | Changes waiting order; CRF still leads encodes in the shared pool |
| Lower encoding limit | Can pause newest encodes until the active count fits |
| Pause encoding | Suspends a live encoder after worker acknowledgment |
| Cancel task | Requests termination; wait for the worker to stop before editing/retrying |
| Retry this stage | Creates a new attempt; old logs remain available |

Release generation is serialized across jobs and consumes an other-task slot.
Agent requests have a separate FIFO queue with one active model request; a worker
task can be waiting there while it still occupies a processing slot.
Pausing an encoder retains process memory and ordinarily a worker slot. It is
not a durable checkpoint. Failed tasks wait for explicit retry.

## Update safely

Back up first. For normal application updates, use the repository's usual code
update procedure, then run:

```sh
./start.sh
```

Add `--gpu` if used. The launcher rebuilds application services and applies
migrations while preserving the existing encoder container and image. General
work and agent requests can be interrupted, so prefer an idle maintenance window.

To update the encoder or its environment:

1. Pause scheduling in **Queue**.
2. Let active encoding and CRF tasks finish. A manually paused encoder is still
   active; resume it to finish, or cancel and wait for it to stop.
3. Run `./start.sh --update-encoder` (add `--gpu` if needed).
4. Check service health and resume scheduling.

The launcher checks the safe-update conditions. Direct Compose recreation or
`docker compose down` bypasses encoder preservation and stops active encoding.
When upgrading an older three-pool scheduler, pause and drain encoding/CRF work
before updating all API/worker services; retire the old `crf` container afterward.
Legacy combined-worker upgrades may use the launcher's temporary bridge until
the original work finishes. Follow launcher messages instead of deleting workers.

## Preview title changes on a separate port

With the existing stack running, start the feature's API and frontend from the
same checkout and private `.env`:

```sh
docker compose -f docker-compose.title-preview.yml up -d --build --wait
```

Open **<http://localhost:8081>** and sign in with the existing `API_TOKEN`.
`TITLE_PORT` and `TITLE_BIND_ADDRESS` override the loopback-only listener;
`TITLE_BACKEND_NETWORK` defaults to `bdripagent_default`.
The preview uses the existing database, media storage, and workers, so changes
made there affect real jobs. It starts no additional worker or encoder and leaves
the application on port 8080 running. No schema migration or startup task
reconciliation runs in the additional API (`API_STARTUP_MAINTENANCE=false`).
The original API and workers keep their normal maintenance responsibilities.
The preview API also reconciles durable source-wide title requests every two
seconds (`TITLE_RECONCILIATION_ENABLED=true`). It waits for running output tasks
and queues ordinary remux, screenshot rendering, and release tasks for the
existing workers. No additional worker or schema migration is required. Keep a
current API running until pending title updates finish; requests survive API
restarts and do not depend on an open browser. The older primary API does not
offer this source-wide workflow until it is updated; use the preview for testing.

To remove only this preview:

```sh
docker compose -f docker-compose.title-preview.yml down
```

## Back up and recover

A useful backup covers **database + media/workspace storage + configuration +
required authentication state**. Protect backups as private data.

1. Pause scheduling and drain active work to obtain a consistent set.
2. Export PostgreSQL and save the dump outside the repository, for example:

   ```sh
   mkdir -p .cache/private-backup
   docker compose exec -T postgres pg_dump -U movie -d movie > .cache/private-backup/database.sql
   ```

3. Back up `STORAGE_ROOT`, your private `.env`, profiles, and behavior config to
   protected external storage. A directory under `.cache` is only staging, not
   protection against host or disk failure.
4. Account for named volumes: `codex-auth`, `douban-profile`, `douban-session`,
   `postgres-data`, `redis-data`, and `ptgen-cache`. Use supported logical exports
   or offline volume backups; do not copy a running PostgreSQL data directory as
   if it were a consistent database backup.
5. Test restoration in an isolated Compose project with separate storage and
   ports. Restore the matching schema/code version and credentials before
   resuming jobs. Do not launch a second worker set against the live database.

PostgreSQL owns task state; Redis transports deliveries. Lost leases become
failed attempts for explicit retry. Source and evidence caches can reduce repeated
preparation, but a lost encoder process restarts encoding from the beginning.

## Removal and retention

**Remove job** cancels queued work and schedules deletion of that job's generated
videos, release bundles, screenshots, logs, and extracted data. Running work must
stop first. Shared caches/uploads remain while another job uses the source;
cleanup can run even with scheduling paused. **The source MKV is preserved.**

**Incoming files → Delete file** permanently deletes an unused source after
confirmation. Only the selected file is read to verify its contents during deletion; browsing does not scan movie bytes.
If a changed file cannot be restored without overwriting a new arrival, the error identifies its recovery path
under the incoming directory. Any retained job, including a completed job, protects its source.
Deleting a job is not an archive operation. Export what you need beforehand.

An encoder exit alone does not retire your previous working video. Cleanup waits for the replacement
to pass validation against the source. A remux of a legacy encode without a recorded file identity
revalidates the retained video; it does not re-encode. A restored copy at the expected path must
match the recorded digest. New muxes keep the release basename inside a per-attempt directory;
use the job’s current final artifact rather than guessing its location. A failed or interrupted
remux does not replace that artifact. A successful replacement retires the superseded mux.
Cleanup preserves unverified or modified failed candidates for inspection under the job’s
`mux-attempts` directory (including private `.reaping-*` subdirectories if cleanup was interrupted or a name was reused).
These are not published finals.
Replaced release metadata defaults to three days' retention; modified backups and current outputs
are protected. Use your own backups for long-term retention.

## Diagnose a problem

Start in **Overview**, **Activity**, or **Agent Live**. Read the failed attempt's
log, fix the cause, and retry that stage. Browser reconnects and page refreshes
do not require restarting the stack.

| Symptom | Check / next action |
| --- | --- |
| First build seems slow | HandBrake compilation and dependency/model downloads; inspect build output |
| Cannot sign in | Use the local `API_TOKEN`; check exported overrides and HTTPS/`COOKIE_SECURE` consistency |
| UI cannot reach API | `docker compose ps`, then API logs; confirm the proxy and forwarded port |
| Source missing | Correct storage mount, complete `.mkv` extension, host permissions; do not use symlinks |
| Review waits or fails | Agent login, FIFO position, model access, task log, timeout; retry after fixing |
| Subtitle alignment fails | Same movie/cut, usable source references, report evidence; provide guidance or a better file |
| No screenshot qualifies | Both sides need B-frames, spacing must hold; add a batch or use the frame picker |
| GPU decode fails | Select CPU and retry; verify toolkit and `--gpu` for acceleration |
| Encode pauses unexpectedly | CRF priority or a lowered queue limit; inspect Queue before restarting anything |
| Permission denied | Check `APP_UID`/`APP_GID`, storage ownership, and launcher permission migration |
| Release fails | Saved source/details, verified screenshots, tracker URL; TTG token only when uploading |
| ZIP unavailable | Automatic preparation is off by default; enable it and allow extra disk space |

For container diagnostics:

```sh
docker compose ps
docker compose logs --tail=100 api worker encoder agent
docker compose exec -T agent codex login status
docker compose exec -T encoder HandBrakeCLI --version
```

Logs and release files can contain private paths, prompts, or tracker information.
Use a redacted excerpt for an issue; never attach `.env`, browser profiles, full
database dumps, or passkey-bearing torrents. See [privacy](privacy.md).
