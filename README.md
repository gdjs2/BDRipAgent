<div align="center">

<img src="docs/site/assets/banner.svg" alt="BDRipAgent — self-hosted video encoding, with you in control" width="880">

# BDRipAgent

**From a ripped MKV to a reviewed encode and a ready-to-share release.**

Deterministic media processing. AI-assisted review. Your final decisions.

[English](README.md) · [简体中文](README.zh-CN.md)

[Get started](docs/site/en/getting-started.md) · [User guide](docs/site/en/tutorial.md) · [Developer guide](docs/site/en/development.md) · [Documentation home](docs/site/index.md)

</div>

---

**First beta: `v0.1.0-beta.1`.** See the [release notes](CHANGELOG.md) for installation, validation, and known limits.

BDRipAgent is a self-hosted video encoding pipeline for **already-ripped MKV files**.
It brings source inspection, track review, CRF analysis, encoding, validation,
remuxing, comparison screenshots, and release files into one browser workspace.
HandBrake, FFmpeg, and MKVToolNix do the media work; a separate Codex service helps
review tracks, repair and align subtitles, suggest Chinese release names, and
optionally select screenshots.

You decide which tracks to keep, how to encode, and which comparisons to export.
Disc ripping happens outside this project. Tracker submission and seeding are
handled separately.

## Why use it?

| Capability | What you get |
| --- | --- |
| **One movie workspace** | A searchable library, source variants, live progress, task history, English/简体中文 UI, and light/dark themes |
| **Informed encoding** | CRF Studio sampling for 1080p SDR profiles; explicit CRF or two-pass bitrate targets; a separate UHD workflow |
| **Tracks you can review** | Audio comparisons, subtitle language/SDH evidence, manual flags and ordering, external audio/subtitle imports |
| **Checks before release** | Full video decoding, frame/timestamp checks, HDR metadata checks where applicable, and background VMAF/XPSNR measurements |
| **Comparison screenshots** | Local filtering or optional agent review, verified B-frame pairs, a manual frame picker, and full-resolution PNGs |
| **Release preparation** | NFO, BBCode, MD5, verified private torrents, optional image uploads, and optional ZIP downloads |

## Quick start

Use a Linux host with Docker Engine, the Docker Compose plugin, Bash, OpenSSL,
`flock`, and permission to access Docker. Allow disk space for source files,
intermediate files, and outputs. The first build compiles media tools and can take
some time. No host Python, Node.js, or media tools are needed to run the app.

```sh
git clone https://github.com/gdjs2/BDRipAgent.git
cd BDRipAgent
./start.sh
```

1. Follow the terminal's Codex login instructions. Track review uses the agent even
   when you choose local screenshot filtering.
2. Open **<http://localhost:8080>**. Sign in with `API_TOKEN` from the locally
   generated `.env`; keep that file private.
3. Add a completed MKV through **Incoming files → Upload videos**, or copy it to
   `data/incoming/`. When copying, use a `.mkv.partial` name and rename after the
   transfer finishes.
4. Choose **New movie job** and follow the [first-encode tutorial](docs/site/en/tutorial.md).

The launcher generates four separate credentials, prepares storage, starts the
services, and retains existing settings. To defer login, run `./start.sh --no-login`;
complete it later with `docker compose exec agent codex login --device-auth`.
For a NAS, set `STORAGE_ROOT` before starting. For remote access, use an
[SSH tunnel or an HTTPS reverse proxy](docs/site/en/getting-started.md#remote-access).

## Your workflow

```text
Source MKV → Scan ─┬→ Track review → Choose tracks ─────────┐
                   └→ CRF analysis / UHD settings          │
                       → Choose target → Encode → Validate ┤
                                                          ↓
                                  Remux → Choose screenshots → Release files
```

Track review and video work can run independently. The queue prioritizes CRF
analysis and can temporarily pause an encode to make room. You can later
[remux tracks or re-encode at a different target](docs/site/en/advanced.md).

## Choose your next step

| I want to… | Read |
| --- | --- |
| Install and run my first job | [Getting started](docs/site/en/getting-started.md) → [First encode](docs/site/en/tutorial.md) |
| Import subtitles, use UHD, or refine screenshots | [Advanced workflows](docs/site/en/advanced.md) |
| Configure storage, integrations, or queue capacity | [Configuration](docs/site/en/configuration.md) |
| Update safely, back up data, or diagnose a failure | [Operations and troubleshooting](docs/site/en/operations.md) |
| Understand or contribute to the code | [Architecture](docs/site/en/architecture.md) · [Development](docs/site/en/development.md) · [Contributing](CONTRIBUTING.md) |
| Check what leaves my server | [Privacy and publication](docs/site/en/privacy.md) · [Security reporting](SECURITY.md) |
| Read in Chinese | [中文说明](README.zh-CN.md) · [中文文档](docs/site/zh/index.md) |

The documentation site is prepared for GitHub Pages. Until it is published,
all guides can be read directly in this repository. See the
[preview and publishing instructions](docs/README.md).

## Scope and important limits

- The current project is under active development. Synthetic regression tests do
  not establish feature-film visual quality; inspect your output before sharing.
- Standard profiles cover progressive SDR; **x265-uhd** has an explicit
  [HDR/Dolby Vision support contract](docs/site/en/advanced.md#uhd-hdr-and-dolby-vision).
  Dolby Vision Profile 7 conversion discards the enhancement layer and requires opt-in.
- Pausing an encoder keeps a live process. It does **not** survive an encoder
  container restart.
- **Removing a job deletes its generated files.** Its source MKV is retained;
  source deletion is a separate, confirmed action. Export what you need first.
- Agent review sends selected evidence to the configured model service. Optional
  metadata lookup, subtitle discovery, and image uploads also use external services.

## Project and acknowledgements

Built with React/TypeScript, FastAPI, Celery, PostgreSQL, Redis, and the Codex CLI.
The media pipeline integrates [HandBrake](https://handbrake.fr/),
[FFmpeg](https://ffmpeg.org/), [MKVToolNix](https://mkvtoolnix.download/),
[BDRip_Scripts](docs/integrations.md), [Sup2Sup](docs/integrations.md),
[Subtitle Edit](https://github.com/SubtitleEdit/subtitleedit), and
[PT-Gen-Refactor](https://github.com/rabbitwit/PT-Gen-Refactor).
See [integration details](docs/integrations.md) for pinned revisions and boundaries.

**License:** this repository currently has no project-level license file. Do not
assume an open-source license has been granted. Third-party components retain
their own licenses. Process and share only media you are authorized to use.
