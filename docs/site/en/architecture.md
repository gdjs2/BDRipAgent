# Architecture

[简体中文](../zh/architecture.md)

**The database owns workflow state; workers run media tools; the agent returns
review suggestions.** Human choices enter through authenticated API operations.

## Service map

```text
Browser → frontend → api → PostgreSQL (jobs, attempts, choices, events)
                       ↘ Redis (task transport)
                           ├→ encoder: CRF + final video encoding
                           └→ worker: scan, tracks, validation, mux, images, releases
                                  └→ agent → Codex model service
                       ↘ ptgen ← douban-browser (optional retained provider login)
```

| Service | Responsibility | Persistence / exposure |
| --- | --- | --- |
| `frontend` | React app, NGINX API and viewer proxy | Only published host port, loopback by default |
| `api` | FastAPI, operator session, decisions, SSE, artifact access | PostgreSQL; source uploads and confirmed deletion |
| `worker` | General media work and task dispatch | Media/workspace/cache bind mounts |
| `encoder` | CRF analysis and HandBrake final encoding | Same storage, separate container preserved on normal updates |
| `agent` | Serialized Codex requests, validated structured responses | Auth volume; read-only prepared evidence mount |
| `postgres` | Authoritative state and admission locking | `postgres-data` named volume |
| `redis` | Celery delivery transport | `redis-data`; not the source of workflow truth |
| `ptgen` | Authenticated internal metadata extraction | Provider cache; no source video or database mount |
| `douban-browser` | Dedicated Chromium/noVNC login and cookie handoff | Private browser/profile volumes; no host port |

`permissions` is a one-shot maintenance helper. `general-upgrade` is a temporary
legacy upgrade bridge; neither is a normal additional processing pool.

## State and parallel work

The main workflow scans, analyzes/chooses an encode, encodes, validates, prepares
tracks, remuxes, prepares screenshots, waits for final selection, renders, and
generates release files. Track review runs in a separate lane so it can overlap
video work. Metadata, quality measurement, screenshot synchronization, and ZIP
preparation also have dedicated task lanes where applicable.

Human gates require track choices, an encoding target, final screenshots, and
release information. Shared approvals may satisfy eligible downstream gates for
sibling variants; they do not replace choosing an encoding target.
Stage definitions live in
[shared/state.py](https://github.com/gdjs2/BDRipAgent/blob/main/shared/state.py),
and reconciliation/transition logic in
[backend/app/services.py](https://github.com/gdjs2/BDRipAgent/blob/main/backend/app/services.py).

## Admission, attempts, and recovery

The database serializes admission and rechecks pause, holds, order, pool limits,
and task priority. Celery delivers work; receiving a message alone does not grant
permission to run it. Workers dispatch queued rows periodically, renew leases,
and fence stale attempts. Each attempt has its own output and log.

Cancellation and timeout terminate subprocess groups. A result is accepted only
while its worker owns the current lease. Expired leases become failed tasks;
retry creates another attempt and can reuse validated preparation checkpoints.
Manifests are database-derived snapshots, not independent mutable state files.

## Source identity and sharing

Unchanged source identity drives shared track choices, release details, screenshot
curation, and imported files. Extraction caches also account for filesystem
identity. Replacing or modifying the source invalidates assumptions; do not edit
an active input in place.

| Shared across source variants | Specific to an encode |
| --- | --- |
| Eligible evidence/extractions, audio and subtitle imports | Codec/profile snapshot and quality target |
| Selected track names, order, languages, flags | Encoded video, validation and quality results |
| Release details and approved revision | Mux/release snapshots and artifact bundles |
| Curated Best source frames | B-frame eligibility, final screenshot set and reservations |

Concurrent edits use revision checks; running tasks consume snapshots. A new
shared choice can schedule a remux without repeating video encoding. This is why
a source-level edit can affect several visible variants.

## Deterministic processing and AI boundaries

Adapters build tool arguments, parse output, verify frames/metadata, and publish
artifacts only after checks. The agent receives bounded prepared evidence and
returns structured decisions. The worker validates identifiers, supplied evidence,
timing fits, and screenshot constraints instead of trusting arbitrary model output.

The Codex subprocess has shell tools disabled, no configured MCP servers, a
read-only sandbox, and no source/completed-video mount. Live web search is enabled
for operations that request it, such as subtitle discovery. It remains a remote
model workflow; selected images, OCR, transcripts, subtitle text, and movie
metadata can leave the host. See [privacy](privacy.md).

## Code ownership

| Path | Responsibility |
| --- | --- |
| [backend/app](https://github.com/gdjs2/BDRipAgent/tree/main/backend/app) | Routes, decision validation, queue, SSE and frontend services |
| [backend/migrations](https://github.com/gdjs2/BDRipAgent/tree/main/backend/migrations) | Alembic schema history |
| [shared](https://github.com/gdjs2/BDRipAgent/tree/main/shared) | Models, configuration, state, media contracts and paths |
| [worker/adapters](https://github.com/gdjs2/BDRipAgent/tree/main/worker/adapters) | Tool integration, parsing and checks |
| [worker/pipeline](https://github.com/gdjs2/BDRipAgent/tree/main/worker/pipeline) | Processing stages and reusable workflow helpers |
| [worker/tasks.py](https://github.com/gdjs2/BDRipAgent/blob/main/worker/tasks.py) | Celery execution, dispatch, leases and recovery |
| [agent](https://github.com/gdjs2/BDRipAgent/tree/main/agent) | Review services, prompt resources and model transport |
| [frontend/src](https://github.com/gdjs2/BDRipAgent/tree/main/frontend/src) | Workspace UI, localization, progress and editing |

Next: [development setup and API conventions](development.md).
