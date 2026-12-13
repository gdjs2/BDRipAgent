# Configuration

[简体中文](../zh/configuration.md)

There are three configuration layers. Change the one that owns the behavior you
need; a profile edit does not rewrite an existing job's saved encoding settings.

| Layer | Location | Owns |
| --- | --- | --- |
| Deployment | `.env`, based on `.env.example` | Storage mounts, credentials, ports, worker capacity, external services |
| Pipeline defaults | `config/application.yaml` | Sampling, timeouts, screenshot policy, agent defaults |
| Encoder profiles | `profiles/*.yaml` | Codec, preset, encoder options, bit depth, analysis range |

Source files: [environment template](https://github.com/gdjs2/BDRipAgent/blob/main/.env.example),
[behavior defaults](https://github.com/gdjs2/BDRipAgent/blob/main/config/application.yaml),
[profiles](https://github.com/gdjs2/BDRipAgent/tree/main/profiles).

## Deployment settings

| Variable | Default / setup | Purpose |
| --- | --- | --- |
| `STORAGE_ROOT` | `./data` | Host location for incoming, jobs, completed, artifacts, cache |
| `BIND_ADDRESS`, `PORT` | `127.0.0.1`, `8080` | Published frontend address and port |
| `COOKIE_SECURE` | `false` | Set `true` for HTTPS; secure cookies require HTTPS |
| `APP_UID`, `APP_GID` | Filled by launcher | Host ownership for application-generated files; use non-root IDs |
| `API_TOKEN` | Generated | Web and API operator credential, at least 24 characters |
| `AGENT_TOKEN` | Generated | Internal worker-to-agent credential |
| `POSTGRES_PASSWORD` | Generated | Application database password |
| `PTGEN_API_TOKEN` | Generated | Internal PT-Gen and Douban-browser credential |
| `WORKER_CAPACITY` | `8` (1–64) | Shared worker-capacity ceiling; distinct from GUI pool limits |
| `QUALITY_THREADS` | `8` (1–64) | Threads for full-video VMAF/XPSNR measurement |
| `OUTPUT_BACKUP_DAYS` | `3`; `0` disables expiry | Retention of replaced release metadata; superseded videos are removed on success |
| `INCOMING_UPLOAD_MAX_BYTES` | `274877906944` (256 GiB) | Maximum incoming MKV upload size |
| `IMDB_TIMEOUT_SECONDS` | `25` | Bounded metadata lookup timeout |
| `TITLE_RECONCILIATION_ENABLED` | `true` | API applies saved source-wide title requests and schedules output regeneration; keep enabled on at least one current API |
| `CODEX_VERSION` | Pinned in template | Codex CLI version built into the agent image |

Exported environment variables override `.env` according to Compose precedence.
Do not run `source .env`; treat it as configuration data. Do not publish
`docker compose config` output, which can contain resolved secrets.

Apply deployment changes through the launcher. Existing encoder containers retain
their environment until a [safe encoder update](operations.md#update-safely).
Changing the database password in `.env` alone does not rotate the password inside
an initialized PostgreSQL volume; coordinate database and service changes.

## Storage map

| Host path | Container path | Content |
| --- | --- | --- |
| `STORAGE_ROOT/incoming` | `/source` | Input MKVs; read-only to media workers, writable to the API for uploads/confirmed deletion |
| `STORAGE_ROOT/jobs` | `/workspace` | Attempts, manifests, retained tracks, uploads, logs |
| `STORAGE_ROOT/completed` | `/completed` | Final per-job MKVs |
| `STORAGE_ROOT/artifacts` | `/artifacts` | Release bundles and optional ZIPs |
| `STORAGE_ROOT/cache` | `/cache` | Shared source evidence, frames, speech models |

PostgreSQL, Redis, Codex authentication, PT-Gen cache, and Douban state use named
volumes. Do not equate copying the media directory with a complete backup.

## Optional external services

| Setting | Required only for |
| --- | --- |
| `TU_TTG_TOKEN` | Uploading selected comparisons to TTG; upload is off by default |
| `PTGEN_DOUBAN_COOKIE` | Manual Douban credentials; the browser connection is the preferred UI flow |
| `PTGEN_TMDB_API_KEY` | TMDB v3 key or v4 read token |
| `PTGEN_IMDB_COOKIE` | Optional provider access when IMDb challenges direct requests |

In **System settings → Douban connection**, connect, reconnect, or forget the
dedicated browser login. Cookies synchronize to PT-Gen without a restart.
Manual cookie values belong only in `.env`; single-quote values containing double
quotes or dollar signs. After manual provider changes, recreate only PT-Gen:

```sh
docker compose up -d --no-deps --force-recreate ptgen
```

Changing `PTGEN_API_TOKEN` requires coordinated recreation of its consumers while
workers are idle; see the [PT-Gen service notes](https://github.com/gdjs2/BDRipAgent/blob/main/ptgen/README.md).
For TTG changes, update both API and general worker when safe. Preserve the GPU
overlay in direct Compose commands if you use it.

## Pipeline defaults

| Setting in `config/application.yaml` | Default | Effect |
| --- | --- | --- |
| `integrations.crf_studio.count` / `seconds` | `10` / `10.0` | Number and length of CRF samples |
| `integrations.audio_review.transcription` / `model` | `true` / `small` | Local speech transcription; first use downloads model weights |
| `integrations.audio_review.max_rounds` | `6` | Audio comparison bound; per-job override is 1–30 |
| `integrations.subtitle_discovery.max_candidates` | `9` | Discovery candidate bound, maximum 12 |
| `integrations.subtitle_discovery.max_seconds` | `1800` | Discovery workflow budget, including waits |
| `integrations.subtitle_review.max_seconds` | `7200` | Separate uploaded-subtitle workflow budget |
| `screenshots.strategy` / `decoder` | `local` / `cuda` | Local curation and GPU scan with CPU fallback |
| `screenshots.best_count` | `30` | Agent recommendation count, 2–40 |
| `screenshots.min_spacing_seconds` | `30` | Final comparison spacing, including sibling variants |
| `agent.model` | `null` | Use the CLI default unless configured |
| `agent.subtitle_cleanup.model` / `reasoning_effort` | See checked-in defaults | Overrides for subtitle text cleanup |
| `agent.busy_timeout_seconds` | `1800` | Agent queue wait budget for applicable operations |
| `agent.screenshots.request_timeout_seconds` / `max_seconds` / `max_sampling_rounds` | `1800` / `7200` / `4` | Screenshot response budget, overall budget, and sampling rounds |

Defaults and snapshots have different lifetimes. New jobs/attempts adopt the
relevant settings; active work may have frozen configuration and prompt versions.
Do not expect an edited file to change a running task. The GUI's final screenshot
selection accepts 1–15 pairs; the legacy screenshot category counts in YAML are
not the final human-selection limit.

## Profiles and saved preferences

Standard profiles are `x264-live`, `x264-animation`, `x265-live`, and
`x265-animation`, plus `x265-live-veryslow` (identical to `x265-live` except for
the `veryslow` encoder preset). `x265-uhd` requires explicit per-job settings. Final standard
encoding reuses the CRF-analysis profile snapshot. Create a new job to compare
another profile or crop.

Queue limits, shared prompts, and automatic ZIP generation are database settings
edited in the GUI. Theme/language preferences are browser-local. Neither belongs
in `.env`, and interface language never changes release content.

Under **System settings → Encoding preferences**, choose the default CRF or 2-pass method for **new jobs**.
Each job still needs explicit target confirmation. The separate **Encoding Bitrate Unit** applies to all
2-pass target inputs, including queued edits and re-encodes. 1 Mbps equals 1,000 Kbps; changing units
does not change a saved target or the units used on calibration charts.

Set **Default profiles for new jobs** separately for **x264 1080p**, **x265 1080p**, and
**x265 UHD**. The **Encoding category** on the new-job form selects the matching
default; paired jobs use each codec's 1080p default. You can override either profile
for that job. Defaults are saved across restarts and do not change existing jobs or
saved encoding settings. If a configured profile is removed, choose an installed
profile or update the default in Settings; an SDR profile is never substituted for UHD.

API clients may omit `analysis_profile` and optionally set `profile_category` to
`x264_1080p`, `x265_1080p` (the default), or `x265_uhd`. Paired requests also resolve
an omitted `second_profile` from the opposite codec's 1080p default. Explicit profile
names remain overrides; if a category is supplied it must match the primary profile.
