# Development and API

[简体中文](../zh/development.md)

## Set up the toolchain

Use **Python 3.12+**, **uv**, and **Node.js 22.18+**. The frontend test command
uses Node's built-in TypeScript stripping. The container images pin their own
Python/tool versions; use the lockfiles to match application dependencies.

From the repository root:

```sh
uv sync --frozen
uv run pytest -q
uv run ruff check .
```

Then, in a separate terminal:

```sh
cd frontend
npm ci
npm test
npm run build
npm run format:check
```

The Python suite uses temporary SQLite databases and storage through fixtures;
PostgreSQL-specific tests and native media checks have additional requirements.
Install FFmpeg/MKVToolNix/HandBrake or use an isolated test image for tests that
need them. Read skips and failures: a unit-suite pass alone does not certify a
native media pipeline or a live model call.

## Run a local API and UI

For actual media processing, the documented runtime is Docker. For API/UI work,
prepare **separate development PostgreSQL and Redis instances**, private
development tokens, and disposable storage. Override the following before
starting local processes, especially if the checkout already contains a live `.env`:

| Settings | Development requirement |
| --- | --- |
| `DATABASE_URL`, `REDIS_URL` | Isolated instances reachable from the host; Compose hostnames are internal to its network |
| `SOURCE_ROOT`, `WORKSPACE_ROOT`, `COMPLETED_ROOT`, `ARTIFACTS_ROOT`, `CACHE_ROOT` | Absolute paths to disposable development folders |
| `API_TOKEN`, `AGENT_TOKEN`, `PTGEN_API_TOKEN` | Development-only values; API token at least 24 characters |
| `AGENT_URL`, `PTGEN_URL`, `DOUBAN_BROWSER_URL` | Development services or mocks; never live production endpoints |
| `COOKIE_SECURE` | `false` for local HTTP |

Create the folders and make PostgreSQL/Redis available first. From the root:

```sh
uv run alembic upgrade head
uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

In another terminal, run `npm run dev` from `frontend/`. Vite proxies `/api` to
`http://localhost:8000`; use the address Vite reports. Its configured development
server binds all interfaces, so use `npm run dev -- --host 127.0.0.1` when you
want loopback-only access. No worker starts with these API/UI commands. To test
processing, use a disposable full stack with its own project name, storage,
volumes, credentials, and port.

## API conventions

The API process provides **<http://127.0.0.1:8000/docs>** and
**<http://127.0.0.1:8000/openapi.json>** in local development. Normal Docker
deployment publishes only the frontend, which proxies `/api`; port 8000 and
the API's `/docs` are not exposed by default.

Authenticate with `Authorization: Bearer <your-development-token>`, or use
`POST /api/session` with a JSON `token` field to receive an HttpOnly session
cookie. `DELETE /api/session` signs out. Do not use query-string credentials.

| Operation | Representative route |
| --- | --- |
| Read configuration / jobs | `GET /api/config`, `GET /api/jobs` |
| Create one / paired variants | `POST /api/jobs`, `POST /api/jobs/pair` |
| Choose another IMDb title for all source variants and rebuild outputs | `PATCH /api/jobs/{job_id}/title` with `{"title":"Saved IMDb name"}` |
| Read/save track choices | `GET /api/jobs/{job_id}/tracks`, `POST /api/jobs/{job_id}/tracks/selection` |
| Confirm an encoding target | `POST /api/jobs/{job_id}/encode-selection` |
| Read/update queue | `GET /api/queue`, `PATCH /api/queue` |
| Retry/cancel/pause/resume | `POST /api/tasks/{task_id}/{retry\|cancel\|pause\|resume}` |
| Save/generate release | `PATCH /api/jobs/{job_id}/release`, `POST /api/jobs/{job_id}/release` |
| Job events | `GET /api/jobs/{job_id}/events` (SSE) |

Use OpenAPI and route schemas for the exact request body and legal stages.
`401` means authentication is required; `409` commonly means the state or saved
revision conflicts with the action; `422` means the payload fails validation.
Read current state before a mutation. A lost response does not prove a mutation
failed, so inspect state before retrying it. SSE reconnects use `Last-Event-ID`;
the UI also polls when necessary.

## Change the pipeline safely

Keep command construction, parsing, and native checks in adapters. Keep state
transitions in the backend/worker contracts and add Alembic migrations for schema
changes. Never edit database task states to bypass a human gate, lease, or
validation failure. A long-running media command must not hold a database lock.

For a new behavior, test the observable result and failure boundary: for example,
selected track order in an actual MKV, stale-attempt rejection, or cancellation
of the correct subprocess group. Keep live agent/network tests opt-in and use
synthetic media by default. Never point mutating browser or acceptance harnesses
at the production API.

| Change | Useful verification |
| --- | --- |
| API/state/queue | Targeted Python tests, concurrency/lease tests, lint |
| Media adapter or tool pin | Real native synthetic fixture plus parser/validation tests |
| UI/layout | Frontend tests/build/format and relevant desktop/mobile browser suite |
| UI strings | English/Chinese coverage, placeholder parity, unchanged generated payloads |
| Documentation | `python scripts/check_docs.py` and strict MkDocs build |

See [native test notes](https://github.com/gdjs2/BDRipAgent/blob/main/docs/testing.md)
and [browser test setup](https://github.com/gdjs2/BDRipAgent/blob/main/frontend/tests/README.md)
for fixture boundaries and isolated execution. Dated results document earlier
runs; record the commands and results for your own change.

## Frontend and localization

Use semantic tokens from `studio.css` and layouts in `workspace.css`.
Frontend-authored labels go through `t` in `i18n.ts`, with translations in
`locales/zh-CN.ts`. Use named placeholders in complete messages. Keep machine
identifiers and API payloads independent of translated labels.

Never translate editable movie metadata, prompts, model responses, source paths,
commands, logs, filenames, or generated NFO/BBCode/torrent content. Appearance and
language are browser preferences, not pipeline settings. See the
[frontend guide](https://github.com/gdjs2/BDRipAgent/blob/main/frontend/README.md).

## Documentation and contributions

Update both languages when behavior changes, check control names against the
current UI, and use fictional examples. Keep proposals clearly marked as plans.
Preview and publication instructions are in the
[documentation maintainer guide](https://github.com/gdjs2/BDRipAgent/blob/main/docs/README.md).
The project has no root license file yet; maintainers must choose one before
claiming a project-wide open-source license.
